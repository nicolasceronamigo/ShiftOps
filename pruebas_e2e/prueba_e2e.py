"""Prueba de integración de punta a punta (navegador + API + base de datos).

Recorre el flujo de la demo con un navegador real (Playwright): orden del POS partida en lotes, pulsaciones con el
teclado (1–6) y con el receptor de botones (F1–F6), tanda de papas, marca doble detectada y corregida desde el panel,
inventario entregado, importación de la proyección con una fila rechazada, reportes de la Vista 2 y exportación CSV,
recetas, estaciones y permisos del encargado. Falla si hay errores de JavaScript o respuestas HTTP con error.

Requisitos: backend en http://localhost:8000 con `cargar_demo` recién ejecutado sobre una base limpia, y frontend en
http://localhost:4200 (`npx ng serve`).

    pip install -r pruebas_e2e/requirements.txt
    python -m playwright install chromium
    python pruebas_e2e/prueba_e2e.py

Ejecútela entre las 11:00 y las 23:59: es el horario que cubre la proyección de la demo (la Freidora solo tiene
tandas planificadas en esas franjas).

Variables opcionales: SHIFTOPS_API, SHIFTOPS_WEB, CHROME_PATH (usar un Chrome ya instalado).
"""
import json
import os
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

API = os.environ.get("SHIFTOPS_API", "http://localhost:8000/api")
WEB = os.environ.get("SHIFTOPS_WEB", "http://localhost:4200")
resultados: list[tuple[str, bool]] = []


def verificar(nombre: str, condicion: bool) -> None:
    resultados.append((nombre, bool(condicion)))
    print(("OK   " if condicion else "FALLA") + "  " + nombre)


def api(ruta: str, cuerpo=None, token=None):
    req = urllib.request.Request(API + ruta, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                 method="POST" if cuerpo is not None else "GET")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Token " + token)
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read() or "null")


def main() -> int:
    pos = api("/auth/login/", {"nombre": "pos", "password": "Pos.2026!"})["token"]
    items = {i["nombre"]: i["id"] for i in api("/items/", token=pos)}
    orden = api("/ordenes/", {"items": [{"item": items["Hamburguesa"], "cantidad": 6},
                                        {"item": items["Papas fritas"], "cantidad": 1}]}, pos)
    lotes = [(l["tarea"], l["cantidad"]) for l in orden["lotes"]]
    verificar("Orden del POS con origen POS", orden["origen"] == "POS")
    verificar("6 hamburguesas con lote máximo 4 se parten en 4 + 2",
              ("Cocinar carne", 4) in lotes and ("Cocinar carne", 2) in lotes)

    errores, http_malas = [], []

    def vigilar(pagina, nombre):
        pagina.on("pageerror", lambda e: errores.append((nombre, str(e))))
        pagina.on("console", lambda m: errores.append((nombre, m.text)) if m.type == "error" else None)
        pagina.on("response", lambda r: http_malas.append((nombre, r.status, r.url))
                  if "/api/" in r.url and r.status >= 400 else None)

    def entrar(pagina, usuario, clave):
        pagina.goto(WEB + "/login")
        pagina.fill("#nombre", usuario)
        pagina.fill("#clave", clave)
        pagina.click("button.btn-primary")

    with sync_playwright() as p:
        opciones = {"args": ["--no-sandbox"]}
        if os.environ.get("CHROME_PATH"):
            opciones["executable_path"] = os.environ["CHROME_PATH"]
        navegador = p.chromium.launch(**opciones)

        # Pantalla de estación: lotes de más de 5 s y luego una pulsación doble en Armado.
        est = navegador.new_page(viewport={"width": 1400, "height": 900})
        vigilar(est, "estación")
        entrar(est, "pantalla", "Pantalla.2026!")
        est.wait_for_url("**/estacion")
        est.wait_for_timeout(1500)
        for tecla in ["2", "F2", "2", "F2", "1", "F1"]:
            est.keyboard.press(tecla)
            est.wait_for_timeout(5600)
        est.keyboard.press("3")
        est.wait_for_timeout(700)
        est.keyboard.press("3")
        est.wait_for_timeout(800)
        est.keyboard.press("F1")          # cola vacía: la Freidora inicia una tanda planificada
        est.wait_for_timeout(1500)
        verificar("La Freidora muestra la tanda en curso", "Freír papas × 50" in est.inner_text("body"))

        # Panel del administrador.
        pg = navegador.new_page(viewport={"width": 1400, "height": 900})
        vigilar(pg, "administrador")
        entrar(pg, "admin", "Admin.2026!")
        pg.wait_for_url("**/panel")
        pg.wait_for_timeout(6000)
        texto = pg.inner_text("body")
        verificar("Indicadores del turno visibles", "ÓRDENES EN CURSO" in texto.upper())
        verificar("Marca por revisar: pulsación doble", "pulsación doble" in texto)
        pg.click("button:has-text('Reabrir')")
        pg.click("button:has-text('Guardar corrección')")
        pg.wait_for_timeout(1500)
        verificar("Corrección registrada", "Corrección registrada" in pg.inner_text("body"))
        verificar("La marca corregida deja de aparecer", pg.locator("button:has-text('Reabrir')").count() == 0)
        fila = pg.locator("tr.table-primary")
        fila.locator("input").fill("12")
        fila.locator("button:has-text('Guardar')").click()
        pg.wait_for_timeout(1200)
        verificar("Inventario entregado registrado", "bolsa(s)" in pg.inner_text("body"))
        pg.wait_for_timeout(10500)
        verificar("La corrección muestra su usuario", "admin" in pg.locator("table").last.inner_text())

        # Vista 1: importación con una fila rechazada y tiempo por porción.
        pg.click("a[href='/vista1']")
        pg.wait_for_timeout(2000)
        csv = os.path.join(tempfile.mkdtemp(), "proyeccion.csv")
        with open(csv, "w", encoding="utf-8") as f:
            f.write("codigo,nombre,unidad,franja,unidades\nPAP-01,Papas,bolsa,12:00-12:59,230\nXX-9,x,bolsa,12:00-12:59,5\n")
        pg.set_input_files("input[type=file]", csv)
        pg.click("button:has-text('Importar')")
        pg.wait_for_timeout(2000)
        texto = pg.inner_text("body")
        verificar("Importación con informe de filas rechazadas", "Fila 3" in texto)
        verificar("Tiempo por porción esperado (240 s / 50 = 4.8 s)", "240 / 4.8" in texto)

        # Vista 2 con la fecha de hoy.
        pg.click("a[href='/vista2']")
        pg.wait_for_timeout(1500)
        pg.fill("input[type=date]", time.strftime("%Y-%m-%d"))
        pg.dispatch_event("input[type=date]", "change")
        pg.wait_for_timeout(2500)
        verificar("Tarjetas de los tres tiempos", "TIEMPO OPERACIONAL" in pg.inner_text("body").upper())
        with pg.expect_download() as descarga:
            pg.click("button:has-text('Exportar CSV')")
        verificar("Exportación CSV", descarga.value.suggested_filename.endswith(".csv"))
        for pestana in ["Acumulación en cola", "Ruta crítica", "Real vs. esperado"]:
            pg.click(f"button:has-text('{pestana}')")
            pg.wait_for_timeout(2000)
            if pestana == "Ruta crítica":
                verificar("Órdenes del día en la ruta crítica", pg.locator(".list-group-item").count() >= 1)
                pg.locator(".list-group-item").first.click()
                pg.wait_for_timeout(1500)
        verificar("Tiempo por porción real y esperado en la comparación", "Tanda real / esp." in pg.inner_text("body"))

        # Recetas y estaciones.
        pg.click("a[href='/recetas']")
        pg.wait_for_timeout(1500)
        pg.fill("input[name=nuevoItem]", "Producto de prueba E2E")
        pg.click("button:has-text('Agregar')")
        pg.wait_for_timeout(1500)
        verificar("Producto creado desde Recetas", "creado" in pg.inner_text("body"))
        pg.click("a[href='/configuracion']")
        pg.wait_for_timeout(1500)
        verificar("Menú «Estaciones y botones»", "Estaciones y botones" in pg.inner_text("nav"))

        # Encargado: sin Vista 1, pero registra el inventario (HU-15).
        enc = navegador.new_page(viewport={"width": 1400, "height": 900})
        vigilar(enc, "encargado")
        entrar(enc, "encargado", "Encargado.2026!")
        enc.wait_for_url("**/panel")
        enc.wait_for_timeout(3000)
        verificar("El encargado no ve la Vista 1", "Vista 1" not in enc.inner_text("nav"))
        fila = enc.locator("tr.table-primary")
        fila.locator("input").fill("13")
        fila.locator("button:has-text('Guardar')").click()
        enc.wait_for_timeout(1200)
        verificar("El encargado registra el inventario", "13 bolsa(s)" in enc.inner_text("body"))
        navegador.close()

    verificar("Sin errores de JavaScript", not errores)
    verificar("Sin respuestas HTTP con error", not http_malas)
    for e in errores + http_malas:
        print("   ", e)
    fallas = [n for n, ok in resultados if not ok]
    print(f"\n{len(resultados) - len(fallas)} de {len(resultados)} verificaciones correctas")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
