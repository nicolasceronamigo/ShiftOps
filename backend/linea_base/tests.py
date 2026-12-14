"""Pruebas de la línea base (Vista 1): importación de la proyección (RF-16), bolsas y tandas (RF-17),
inventario entregado (RF-18) y tiempos esperados con su fuente (RF-14)."""
import io
import os

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from recetas.models import FuenteDato, TiempoEsperado

from . import servicios
from .models import Insumo, LineaBaseProyeccion

ENCABEZADO = "codigo,nombre,unidad_inventario,franja,unidades\n"


class BaseLinea(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        LineaBaseProyeccion.objects.all().delete()

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c

    def subir(self, cliente, nombre, contenido):
        return cliente.post("/api/linea-base/importar/", {"archivo": SimpleUploadedFile(nombre, contenido)},
                            format="multipart")


class ImportacionTest(BaseLinea):
    def test_rf16_una_proyeccion_valida_se_importa_sin_errores(self):
        csv = (ENCABEZADO + "PAP-01,Papas prefritas,bolsa,12:00-12:59,230\n"
               "PAP-01,Papas prefritas,bolsa,13:00-13:59,260\n").encode()
        r = servicios.importar_proyeccion("proyeccion.csv", csv)
        self.assertEqual((r["cargadas"], r["actualizadas"], r["rechazadas"]), (2, 0, 0))
        self.assertEqual(LineaBaseProyeccion.objects.get(franja_horaria="12:00-12:59").insumo_proyectado, 230)

    def test_rf16_codigos_desconocidos_se_informan_y_no_se_cargan(self):
        csv = (ENCABEZADO + "PAP-01,Papas prefritas,bolsa,12:00-12:59,230\n"
               "XXX-99,Inexistente,bolsa,12:00-12:59,50\n").encode()
        r = servicios.importar_proyeccion("p.csv", csv)
        self.assertEqual((r["cargadas"], r["rechazadas"]), (1, 1))
        self.assertEqual(r["errores"][0]["fila"], 3)
        self.assertIn("desconocido", r["errores"][0]["motivo"])
        self.assertFalse(LineaBaseProyeccion.objects.filter(insumo__codigo="XXX-99").exists())
        self.assertEqual(Insumo.objects.count(), 1)  # el código desconocido no crea insumos

    def test_rf16_franjas_y_cantidades_invalidas_se_informan(self):
        csv = (ENCABEZADO + "PAP-01,x,bolsa,12:00-13:59,100\n"      # franja de dos horas
               "PAP-01,x,bolsa,25:00-25:59,100\n"                    # hora inexistente
               "PAP-01,x,bolsa,14:00-14:59,abc\n"                    # cantidad no numérica
               "PAP-01,x,bolsa,15:00-15:59,-5\n"                     # cantidad negativa
               "PAP-01,x,bolsa,16:00-16:59,12.5\n"                   # cantidad no entera
               "PAP-01,x,bolsa,17:00-17:59,40\n"                     # válida
               "PAP-01,x,bolsa,17:00-17:59,41\n").encode()           # franja repetida
        r = servicios.importar_proyeccion("p.csv", csv)
        self.assertEqual((r["cargadas"], r["rechazadas"]), (1, 6))
        self.assertEqual(LineaBaseProyeccion.objects.get().franja_horaria, "17:00-17:59")

    def test_separador_punto_y_coma_y_tildes_en_los_encabezados(self):
        csv = "Código;Nombre;Unidad de inventario;Franja;Unidades por franja\nPAP-01;Papas;bolsa;12:00-12:59;230\n"
        r = servicios.importar_proyeccion("p.csv", csv.encode("latin-1"))
        self.assertEqual(r["cargadas"], 1)

    def test_importar_de_nuevo_actualiza_y_acepta_inventario_entregado(self):
        servicios.importar_proyeccion("p.csv", (ENCABEZADO + "PAP-01,x,bolsa,12:00-12:59,230\n").encode())
        csv = ("codigo,franja,unidades,inventario_entregado\nPAP-01,12:00-12:59,300,15\n").encode()
        r = servicios.importar_proyeccion("p.csv", csv)
        self.assertEqual((r["cargadas"], r["actualizadas"]), (0, 1))
        p = LineaBaseProyeccion.objects.get()
        self.assertEqual((p.insumo_proyectado, p.inventario_entregado), (300, 15))

    def test_excel(self):
        libro = Workbook()
        hoja = libro.active
        hoja.append(["codigo", "nombre", "unidad", "franja", "unidades"])
        hoja.append(["PAP-01", "Papas", "bolsa", "12:00-12:59", 230.0])   # Excel entrega números como float
        hoja.append(["PAP-01", "Papas", "bolsa", "13:00-13:59", 260])
        buffer = io.BytesIO()
        libro.save(buffer)
        r = servicios.importar_proyeccion("proyeccion.xlsx", buffer.getvalue())
        self.assertEqual(r["cargadas"], 2)
        self.assertEqual(LineaBaseProyeccion.objects.get(franja_horaria="12:00-12:59").insumo_proyectado, 230)

    def test_archivos_no_admitidos_o_dañados(self):
        for nombre, contenido, texto in [
            ("p.txt", b"x", "Formato no admitido"),
            ("p.xlsx", b"esto no es un excel", "No se pudo leer"),
            ("p.csv", b"", "vacío"),
            ("p.csv", b"foo,bar\n1,2\n", "Faltan columnas obligatorias"),
            ("p.csv", b"x" * (servicios.MAX_BYTES + 1), "máximo de 2 MB"),
        ]:
            with self.assertRaisesMessage(ValueError, texto):
                servicios.importar_proyeccion(nombre, contenido)

    def test_cs04_un_codigo_con_inyeccion_se_trata_como_texto_y_no_cambia_nada(self):
        antes = (Insumo.objects.count(), LineaBaseProyeccion.objects.count())
        csv = (ENCABEZADO + "' OR 1=1 --,x,bolsa,12:00-12:59,10\n"
               "PAP-01'; DROP TABLE Insumo;--,x,bolsa,12:00-12:59,10\n").encode()
        r = servicios.importar_proyeccion("p.csv", csv)
        self.assertEqual((r["cargadas"], r["rechazadas"]), (0, 2))
        self.assertEqual((Insumo.objects.count(), LineaBaseProyeccion.objects.count()), antes)

    def test_api_solo_el_administrador_importa(self):
        csv = (ENCABEZADO + "PAP-01,x,bolsa,12:00-12:59,230\n").encode()
        self.assertEqual(self.subir(self.login("encargado", "Encargado.2026!"), "p.csv", csv).status_code, 403)
        self.assertEqual(self.subir(self.login("pantalla", "Pantalla.2026!"), "p.csv", csv).status_code, 403)
        self.assertEqual(self.subir(APIClient(), "p.csv", csv).status_code, 401)
        r = self.subir(self.login("admin", "Admin.2026!"), "p.csv", csv)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data["cargadas"], 1)
        self.assertEqual(self.login("admin", "Admin.2026!").post("/api/linea-base/importar/", {},
                                                                format="multipart").status_code, 400)


class BolsasTandasTest(BaseLinea):
    def test_rf17_bolsas_y_tandas_coinciden_con_el_calculo_manual(self):
        servicios.importar_proyeccion("p.csv", (ENCABEZADO + "PAP-01,x,bolsa,12:00-12:59,230\n").encode())
        enc = self.login("encargado", "Encargado.2026!")
        f = enc.get("/api/linea-base/bolsas-tandas/?incremento=0.10").data["filas"][0]
        # 230 × 1,10 / 25 = 10,12 → 11 bolsas; 11 bolsas / 2 por parada = 5,5 → 6 tandas; 25 × 2 = 50 porciones por tanda.
        self.assertEqual((f["bolsas"], f["tandas"], f["porciones_por_tanda"]), (11, 6, 50))

    def test_sin_parametro_usa_el_incremento_configurado(self):
        servicios.importar_proyeccion("p.csv", (ENCABEZADO + "PAP-01,x,bolsa,12:00-12:59,250\n").encode())
        enc = self.login("encargado", "Encargado.2026!")
        # Con 10 % (por defecto): 250 × 1,10 / 25 = 11 bolsas exactas, sin redondeo hacia arriba.
        self.assertEqual(enc.get("/api/linea-base/bolsas-tandas/").data["filas"][0]["bolsas"], 11)
        self.assertEqual(enc.get("/api/linea-base/bolsas-tandas/?incremento=0").data["filas"][0]["bolsas"], 10)
        self.assertEqual(enc.get("/api/linea-base/bolsas-tandas/?incremento=abc").status_code, 400)
        self.assertEqual(enc.get("/api/linea-base/bolsas-tandas/?incremento=9").status_code, 400)

    def test_rf18_el_encargado_registra_el_inventario_entregado(self):
        servicios.importar_proyeccion("p.csv", (ENCABEZADO + "PAP-01,x,bolsa,12:00-12:59,230\n").encode())
        p = LineaBaseProyeccion.objects.get()
        enc = self.login("encargado", "Encargado.2026!")
        r = enc.post(f"/api/proyecciones/{p.id}/inventario/", {"inventario_entregado": 12}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        self.assertEqual(p.inventario_entregado, 12)
        for malo in (-1, "x", None, 10 ** 6):
            self.assertEqual(enc.post(f"/api/proyecciones/{p.id}/inventario/", {"inventario_entregado": malo},
                                      format="json").status_code, 400)
        self.assertEqual(self.login("pantalla", "Pantalla.2026!").post(
            f"/api/proyecciones/{p.id}/inventario/", {"inventario_entregado": 1}, format="json").status_code, 403)

    def test_franja_invalida_en_el_crud_se_rechaza(self):
        admin = self.login("admin", "Admin.2026!")
        insumo = Insumo.objects.get()
        r = admin.post("/api/proyecciones/", {"insumo": insumo.id, "franja_horaria": "12-13", "insumo_proyectado": 5},
                       format="json")
        self.assertEqual(r.status_code, 400)


class TiemposEsperadosTest(BaseLinea):
    def test_rf14_cada_tarea_tiene_tiempo_por_franja_con_su_fuente_y_el_producto_respeta_dependencias(self):
        enc = self.login("encargado", "Encargado.2026!")
        productos = {p["nombre"]: p for p in enc.get("/api/items/proceso-esperado/").data}
        ham = productos["Hamburguesa"]
        self.assertEqual((ham["total_punta"], ham["total_valle"]), (360, 310))  # cadena 180+120+60 y 160+100+50
        paso = next(p for p in ham["pasos"] if p["tarea"] == "Cocinar carne")
        self.assertEqual((paso["punta"]["duracion"], paso["valle"]["duracion"]), (180, 160))
        self.assertEqual(paso["punta"]["fuente"], FuenteDato.ESTIMACION)

    def test_la_fuente_del_dato_se_puede_registrar(self):
        admin = self.login("admin", "Admin.2026!")
        te = TiempoEsperado.objects.first()
        r = admin.patch(f"/api/tiempos-esperados/{te.id}/", {"fuente": "LEVANTAMIENTO"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(admin.patch(f"/api/tiempos-esperados/{te.id}/", {"fuente": "RUMOR"}, format="json").status_code, 400)
        self.assertEqual(admin.patch(f"/api/tiempos-esperados/{te.id}/", {"duracion_esperada": 0}, format="json").status_code, 400)
        enc = self.login("encargado", "Encargado.2026!")  # los tiempos esperados son de la Vista 1 (Administrador)
        self.assertEqual(enc.patch(f"/api/tiempos-esperados/{te.id}/", {"fuente": "ESTIMACION"}, format="json").status_code, 403)

    def test_rf02_el_encargado_define_recetas_y_se_rechazan_ciclos_y_tareas_sin_estacion(self):
        enc = self.login("encargado", "Encargado.2026!")
        item = enc.post("/api/items/", {"nombre": "Ensalada"}, format="json").data["id"]
        tarea = enc.post("/api/tareas/", {"nombre": "Picar", "cantidad_lote": 5}, format="json").data["id"]
        # Sin estación asignada no se puede usar en una receta.
        r = enc.post("/api/tareas-items/", {"tarea": tarea, "item": item}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("estación", str(r.data))
        from operacion.models import Estacion
        est = Estacion.objects.get(nombre="Armado").id
        self.assertEqual(enc.post("/api/tareas-estaciones/", {"tarea": tarea, "estacion": est}, format="json").status_code, 201)
        a = enc.post("/api/tareas-items/", {"tarea": tarea, "item": item}, format="json").data["id"]
        tarea2 = enc.post("/api/tareas/", {"nombre": "Aderezar", "cantidad_lote": 5}, format="json").data["id"]
        enc.post("/api/tareas-estaciones/", {"tarea": tarea2, "estacion": est}, format="json")
        b = enc.post("/api/tareas-items/", {"tarea": tarea2, "item": item}, format="json").data["id"]
        self.assertEqual(enc.post("/api/dependencias/", {"tarea_item": b, "tarea_predecesora": a}, format="json").status_code, 201)
        r = enc.post("/api/dependencias/", {"tarea_item": a, "tarea_predecesora": b}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("ciclo", str(r.data))


class TandasIniciadasYProducidasTest(BaseLinea):
    """Revisión de código: una tanda en curso ocupa su lugar en el plan, pero no cuenta como producida."""

    def test_en_curso_no_es_produccion(self):
        from datetime import timedelta
        from django.utils import timezone
        from operacion import servicios as op
        ahora = timezone.localtime().replace(minute=10, second=0, microsecond=0)
        servicios.importar_proyeccion("p.csv", (ENCABEZADO + f"PAP-01,x,bolsa,{servicios.etiqueta_franja(ahora)},230\n").encode())
        op.procesar_pulsacion("1", ahora)                                  # inicia la primera tanda
        t = servicios.tandas_planificadas(ahora + timedelta(minutes=1))[0]
        self.assertEqual((t["planificadas"], t["iniciadas"], t["producidas"], t["en_curso"], t["pendientes"]),
                         (6, 1, 0, 1, 5))
        op.procesar_pulsacion("1", ahora + timedelta(minutes=4))           # la termina
        t = servicios.tandas_planificadas(ahora + timedelta(minutes=5))[0]
        self.assertEqual((t["iniciadas"], t["producidas"], t["en_curso"], t["pendientes"]), (1, 1, 0, 5))
