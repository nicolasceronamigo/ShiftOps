"""Pruebas de los reportes (RF-07 a RF-12, RF-15, RF-18) con un escenario de tiempos conocidos, para comparar con
el cálculo manual.

Escenario (día anterior, franja punta 12:00-12:59). Esperados: Cocinar carne 180 s, Armar 120 s, Despachar 60 s.

  Orden 1 (1 hamburguesa) llega 12:00:00      Orden 2 (1 hamburguesa) llega 12:00:30
  Plancha  12:01:00 → 12:04:00 (180 s)        Plancha  12:04:05 → 12:06:05 (120 s)
  Armado   12:04:30 → 12:06:30 (120 s)        Armado   12:06:40 → 12:09:40 (180 s)
  Despacho 12:07:00 → 12:08:00 (60 s)         Despacho 12:10:00 → 12:11:00 (60 s)
"""
import csv
import io
import json
import os
import tempfile
from datetime import datetime, timedelta, time

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from bitacora.models import BitacoraEvento, TipoEvento
from config import ajustes
from holding.servicios import procesar_mermas
from linea_base.models import Insumo, LineaBaseProyeccion
from operacion import servicios as op
from operacion.models import Estacion
from ordenes.models import Orden
from ordenes.servicios import LineaOrden, registrar_orden
from recetas.models import Item

from . import calculos, servicios

FREIDORA, PLANCHA, ARMADO, DESPACHO = "1", "2", "3", "4"


class BaseEscenario(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        cls.hamburguesa = Item.objects.get(nombre="Hamburguesa")
        cls.papas = Item.objects.get(nombre="Papas fritas")

    def setUp(self):
        # Los ajustes se guardan en un archivo temporal para no tocar el del proyecto.
        self._tmp = tempfile.mkdtemp()
        self._previo = os.environ.get("SHIFTOPS_AJUSTES")
        os.environ["SHIFTOPS_AJUSTES"] = os.path.join(self._tmp, "ajustes.json")
        self.dia = (timezone.localtime() - timedelta(days=1)).date()
        self.fecha = self.dia.isoformat()

    def tearDown(self):
        if self._previo is None:
            os.environ.pop("SHIFTOPS_AJUSTES", None)
        else:
            os.environ["SHIFTOPS_AJUSTES"] = self._previo

    def h(self, hms: str, dia=None) -> datetime:
        hh, mm, ss = (int(x) for x in hms.split(":"))
        return timezone.make_aware(datetime.combine(dia or self.dia, time(hh, mm, ss)))

    def pulsar(self, tecla, hms):
        return op.procesar_pulsacion(tecla, self.h(hms))

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c

    def escenario(self):
        self.o1 = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:00"))
        self.o2 = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:30"))
        for tecla, hms in [(PLANCHA, "12:01:00"), (PLANCHA, "12:04:00"), (ARMADO, "12:04:30"),
                           (PLANCHA, "12:04:05"), (PLANCHA, "12:06:05"), (ARMADO, "12:06:30"),
                           (ARMADO, "12:06:40"), (DESPACHO, "12:07:00"), (DESPACHO, "12:08:00"),
                           (ARMADO, "12:09:40"), (DESPACHO, "12:10:00"), (DESPACHO, "12:11:00")]:
            pass
        # Las pulsaciones se aplican en orden cronológico.
        eventos = [("12:01:00", PLANCHA), ("12:04:00", PLANCHA), ("12:04:05", PLANCHA), ("12:04:30", ARMADO),
                   ("12:06:05", PLANCHA), ("12:06:30", ARMADO), ("12:06:40", ARMADO), ("12:07:00", DESPACHO),
                   ("12:08:00", DESPACHO), ("12:09:40", ARMADO), ("12:10:00", DESPACHO), ("12:11:00", DESPACHO)]
        for hms, tecla in sorted(eventos):
            self.pulsar(tecla, hms)


class TiemposYEstadisticasTest(BaseEscenario):
    def setUp(self):
        super().setUp()
        self.escenario()

    def test_rf07_los_tres_tiempos_coinciden_con_el_calculo_manual(self):
        enc = self.login("encargado", "Encargado.2026!")
        ordenes = {o["id"]: o["tiempos"] for o in enc.get("/api/ordenes/").data}
        self.assertEqual((ordenes[self.o1.id]["tiempo_en_cola"], ordenes[self.o1.id]["tiempo_operacional"],
                          ordenes[self.o1.id]["tiempo_entrega"]), (60, 420, 480))
        self.assertEqual((ordenes[self.o2.id]["tiempo_en_cola"], ordenes[self.o2.id]["tiempo_operacional"],
                          ordenes[self.o2.id]["tiempo_entrega"]), (215, 415, 630))

    def test_rf05_la_orden_queda_lista_para_entrega_al_terminar_su_ultimo_lote(self):
        enc = self.login("encargado", "Encargado.2026!")
        self.assertTrue(all(o["lista_para_entrega"] for o in enc.get("/api/ordenes/").data))
        nueva = registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        self.assertFalse(enc.get(f"/api/ordenes/{nueva.id}/").data["lista_para_entrega"])

    def test_rf12_estadisticas_por_estacion(self):
        res = servicios.estadisticas_agrupadas("en_estacion", "estacion", servicios.rango_de_fecha(self.fecha))
        filas = {f["grupo"]: f for f in res["filas"]}
        plancha = filas["Plancha"]  # valores 180 y 120
        self.assertEqual(plancha["n"], 2)
        self.assertAlmostEqual(plancha["promedio"], 150)
        self.assertAlmostEqual(plancha["mediana"], 150)
        self.assertAlmostEqual(plancha["desviacion_estandar"], 42.4264, places=3)
        self.assertAlmostEqual(plancha["percentil_90"], 174)   # 120 + 0,9 × (180 − 120)
        self.assertEqual((plancha["minimo"], plancha["maximo"]), (120, 180))
        self.assertEqual(filas["Despacho"]["promedio"], 60)
        self.assertEqual(filas["Despacho"]["desviacion_estandar"], 0)

    def test_rf12_estadisticas_de_los_tiempos_de_la_orden_por_franja(self):
        res = servicios.estadisticas_agrupadas("orden_entrega", "tipo_franja", servicios.rango_de_fecha(self.fecha))
        f = res["filas"][0]
        self.assertEqual((f["grupo"], f["n"], f["promedio"], f["mediana"], f["minimo"], f["maximo"]),
                         ("PUNTA", 2, 555, 555, 480, 630))
        self.assertAlmostEqual(f["percentil_90"], 615)  # 480 + 0,9 × 150
        por_producto = servicios.estadisticas_agrupadas("orden_cola", "producto", servicios.rango_de_fecha(self.fecha))
        self.assertEqual(por_producto["filas"][0]["grupo"], "Hamburguesa")
        self.assertAlmostEqual(por_producto["filas"][0]["promedio"], (60 + 215) / 2)

    def test_rf12_esperas_en_cola_y_secuencial_se_separan(self):
        rango = servicios.rango_de_fecha(self.fecha)
        cola = servicios.estadisticas_agrupadas("espera_cola", "estacion", rango)["filas"]
        self.assertEqual([f["grupo"] for f in cola], ["Plancha"])            # solo los lotes sin predecesoras
        self.assertEqual(cola[0]["promedio"], (60 + 215) / 2)
        sec = {f["grupo"]: f for f in servicios.estadisticas_agrupadas("espera_secuencial", "estacion", rango)["filas"]}
        self.assertEqual(sec["Armado"]["promedio"], (30 + 35) / 2)
        self.assertEqual(sec["Despacho"]["promedio"], (30 + 20) / 2)

    def test_rf12_por_tarea_y_por_franja_horaria(self):
        rango = servicios.rango_de_fecha(self.fecha)
        por_tarea = {f["grupo"]: f for f in servicios.estadisticas_agrupadas("en_estacion", "tarea", rango)["filas"]}
        self.assertEqual(por_tarea["Armar hamburguesa"]["promedio"], 150)
        por_franja = servicios.estadisticas_agrupadas("en_estacion", "franja", rango)["filas"]
        self.assertEqual([f["grupo"] for f in por_franja], ["12:00-12:59"])
        self.assertEqual(por_franja[0]["n"], 6)

    def test_rf12_la_api_valida_los_parametros_y_el_acceso(self):
        enc = self.login("encargado", "Encargado.2026!")
        base = "/api/reportes/estadisticas/"
        self.assertEqual(enc.get(base + "?medida=otra").status_code, 400)
        self.assertEqual(enc.get(base + "?medida=orden_entrega&por=estacion").status_code, 400)
        self.assertEqual(enc.get(base + "?medida=en_estacion&por=estacion&fecha=ayer").status_code, 400)
        self.assertEqual(enc.get(base + "?medida=en_estacion&por=estacion&fecha=" + self.fecha).status_code, 200)
        self.assertEqual(self.login("pantalla", "Pantalla.2026!").get(base).status_code, 403)
        self.assertEqual(APIClient().get(base).status_code, 401)

    def test_hu12_el_csv_tiene_las_mismas_cifras_que_el_reporte_y_no_incluye_trabajadores(self):
        admin = self.login("admin", "Admin.2026!")
        url = f"/api/reportes/estadisticas/?medida=en_estacion&por=estacion&fecha={self.fecha}"
        pantalla = admin.get(url).data["filas"]
        r = admin.get(url + "&formato=csv")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/csv"))
        texto = r.content.decode("utf-8-sig")
        filas = list(csv.DictReader(io.StringIO(texto)))
        self.assertEqual(list(filas[0]), ["estacion", "n", "promedio", "mediana", "desviacion_estandar",
                                          "percentil_90", "minimo", "maximo"])
        for f_csv, f_api in zip(filas, pantalla):
            self.assertEqual(f_csv["estacion"], f_api["grupo"])
            self.assertAlmostEqual(float(f_csv["promedio"]), f_api["promedio"], places=1)
            self.assertAlmostEqual(float(f_csv["percentil_90"]), f_api["percentil_90"], places=1)
        for prohibido in ("usuario", "nombre", "trabajador", "operario", "password"):
            self.assertNotIn(prohibido, texto.lower().splitlines()[0])

    def test_el_csv_neutraliza_formulas(self):
        self.assertEqual(servicios.sanear_celda("=HYPERLINK(\"x\")"), "'=HYPERLINK(\"x\")")
        self.assertEqual(servicios.sanear_celda("@cmd"), "'@cmd")
        self.assertEqual(servicios.sanear_celda("Plancha"), "Plancha")
        self.assertEqual(servicios.sanear_celda(12.5), 12.5)


class AcumulacionTest(BaseEscenario):
    def h0(self, s):
        return datetime.strptime("2026-12-01 " + s, "%Y-%m-%d %H:%M:%S")

    def test_rf08_calculo_puro_con_conteo_manual(self):
        # Lotes disponibles: A 12:00→12:01, B 12:00:30→12:04, C 12:16→(sigue esperando).
        intervalos = [(self.h0("12:00:00"), self.h0("12:01:00")), (self.h0("12:00:30"), self.h0("12:04:00")),
                      (self.h0("12:16:00"), None)]
        franjas = calculos.acumulacion_cola(intervalos, self.h0("12:00:00"), self.h0("12:45:00"))
        self.assertEqual([(f["maximo"], f["al_cierre"]) for f in franjas], [(2, 0), (1, 1), (1, 1)])

    def test_rf08_un_lote_que_comienza_apenas_queda_disponible_no_se_cuenta(self):
        r = calculos.acumulacion_cola([(self.h0("12:05:00"), self.h0("12:05:00"))], self.h0("12:00:00"),
                                      self.h0("12:15:00"))
        self.assertEqual(r[0]["maximo"], 0)

    def test_rf08_servicio_con_el_escenario(self):
        BaseEscenario.escenario(self)
        res = servicios.acumulacion(servicios.rango_de_fecha(self.fecha))
        plancha = next(e for e in res["estaciones"] if e["estacion"] == "Plancha")["franjas"]
        f0 = next(f for f in plancha if timezone.localtime(f["desde"]).strftime("%H:%M") == "12:00")
        # A las 12:00:30 esperan los lotes de las dos órdenes (la 1 desde 12:00:00 y la 2 desde 12:00:30).
        self.assertEqual((f0["maximo"], f0["al_cierre"]), (2, 0))
        self.assertTrue(all(f["desde"] < f["hasta"] for f in plancha))
        self.assertEqual(servicios.acumulacion(servicios.rango_de_fecha("2020-01-01"))["estaciones"][0]["franjas"], [])

    def test_rf08_la_api(self):
        BaseEscenario.escenario(self)
        enc = self.login("encargado", "Encargado.2026!")
        r = enc.get("/api/reportes/acumulacion/?fecha=" + self.fecha)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["franja_minutos"], 15)


class RutaCriticaTest(BaseEscenario):
    def test_calculo_puro_con_tramos_que_suman_el_tiempo_de_entrega(self):
        t = lambda s: datetime.strptime("2026-12-01 " + s, "%Y-%m-%d %H:%M:%S")
        pasos = [calculos.PasoReal(1, "Cocinar", "Plancha", t("12:01:00"), t("12:04:00"), []),
                 calculos.PasoReal(2, "Armar", "Armado", t("12:04:30"), t("12:06:30"), [1]),
                 calculos.PasoReal(3, "Despachar", "Despacho", t("12:07:00"), t("12:08:00"), [2])]
        r = calculos.ruta_critica_real(t("12:00:00"), pasos)
        self.assertEqual([x["tarea"] for x in r["camino"]], ["Cocinar", "Armar", "Despachar"])
        self.assertEqual([x["tramo"] for x in r["camino"]], [240, 150, 90])
        self.assertEqual(r["total"], 480)
        self.assertAlmostEqual(r["aporte_por_estacion"]["Plancha"], 50.0)
        self.assertAlmostEqual(sum(r["aporte_por_estacion"].values()), 100.0)
        self.assertEqual((r["camino"][1]["espera"], r["camino"][1]["en_estacion"]), (30, 120))

    def test_con_tareas_en_paralelo_la_ruta_pasa_por_la_que_termino_ultima(self):
        t = lambda s: datetime.strptime("2026-12-01 " + s, "%Y-%m-%d %H:%M:%S")
        pasos = [calculos.PasoReal(1, "A", "E1", t("12:00:00"), t("12:03:00"), []),
                 calculos.PasoReal(2, "B", "E2", t("12:00:00"), t("12:05:00"), []),
                 calculos.PasoReal(3, "C", "E3", t("12:05:00"), t("12:06:00"), [1, 2])]
        r = calculos.ruta_critica_real(t("12:00:00"), pasos)
        self.assertEqual([x["tarea"] for x in r["camino"]], ["B", "C"])
        self.assertEqual(r["total"], 360)

    def test_una_orden_en_curso_no_tiene_ruta_real(self):
        t = lambda s: datetime.strptime("2026-12-01 " + s, "%Y-%m-%d %H:%M:%S")
        self.assertIsNone(calculos.ruta_critica_real(
            t("12:00:00"), [calculos.PasoReal(1, "A", "E1", t("12:00:00"), None, [])]))

    def test_rf09_ruta_critica_real_y_esperada_de_una_orden(self):
        self.escenario()
        enc = self.login("encargado", "Encargado.2026!")
        r1 = enc.get(f"/api/ordenes/{self.o1.id}/ruta-critica/").data
        self.assertTrue(r1["completa"])
        self.assertEqual([x["tarea"] for x in r1["real"]["camino"]], ["Cocinar carne", "Armar hamburguesa", "Despachar"])
        self.assertEqual(r1["real"]["total"], 480)        # = tiempo de entrega de la orden 1
        self.assertEqual(r1["esperada"]["total"], 360)    # 180 + 120 + 60
        self.assertEqual(r1["diferencia_segundos"], 120)
        self.assertAlmostEqual(r1["real"]["aporte_por_estacion"]["Plancha"], 50.0)
        r2 = enc.get(f"/api/ordenes/{self.o2.id}/ruta-critica/").data
        self.assertEqual([x["tramo"] for x in r2["real"]["camino"]], [335, 215, 80])
        self.assertEqual(r2["real"]["total"], 630)
        self.assertAlmostEqual(r2["real"]["aporte_por_estacion"]["Plancha"], 335 / 630 * 100)

    def test_rf09_orden_incompleta_solo_muestra_la_esperada(self):
        nueva = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:00"))
        r = servicios.ruta_critica_orden(nueva)
        self.assertFalse(r["completa"])
        self.assertIsNone(r["real"])
        self.assertEqual(r["esperada"]["total"], 360)

    def test_rf09_la_ruta_de_una_tanda_interna_no_se_consulta(self):
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(enc.get("/api/ordenes/999999/ruta-critica/").status_code, 404)


class UtilizacionYRecomendacionesTest(BaseEscenario):
    def test_rf10_utilizacion_y_recomendacion_por_espera_en_cola(self):
        self.escenario()
        ahora = self.h("14:00:00")
        res = servicios.recomendaciones(servicios.rango_de_fecha(self.fecha), ahora)
        util = {f["estacion"]: f for f in res["filas"]}
        # Plancha estuvo ocupada 180 + 120 = 300 s de los 3600 s de la franja.
        self.assertAlmostEqual(util["Plancha"]["utilizacion"], 8.3, places=1)
        self.assertAlmostEqual(util["Despacho"]["utilizacion"], 3.3, places=1)
        # Espera promedio de Plancha: (60 + 215) / 2 = 137,5 s, sobre su umbral de 120 s.
        self.assertEqual(util["Plancha"]["espera_promedio"], 137.5)
        recs = res["recomendaciones"]
        self.assertEqual([(r["estacion"], r["franja"]) for r in recs], [("Plancha", "12:00-12:59")])
        self.assertIn("espera promedio en cola", recs[0]["motivos"][0])
        self.assertIn("Reforzar Plancha", recs[0]["recomendacion"])

    def test_rf10_el_umbral_de_utilizacion_es_configurable(self):
        self.escenario()
        ajustes.guardar({"umbral_utilizacion": 0.05})
        res = servicios.recomendaciones(servicios.rango_de_fecha(self.fecha), self.h("14:00:00"))
        estaciones = {r["estacion"] for r in res["recomendaciones"]}
        self.assertEqual(estaciones, {"Plancha", "Armado"})  # 8,3 % > 5 %; Despacho (3,3 %) no

    def test_sin_actividad_no_hay_recomendaciones(self):
        res = servicios.recomendaciones(servicios.rango_de_fecha(self.fecha), self.h("14:00:00"))
        self.assertEqual((res["filas"], res["recomendaciones"]), ([], []))

    def test_rf10_comparacion_del_tiempo_en_estacion_antes_y_despues_del_refuerzo(self):
        o1 = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:00"))
        self.pulsar(PLANCHA, "12:00:00")
        self.pulsar(PLANCHA, "12:03:00")   # 180 s por unidad con 1 persona
        plancha = Estacion.objects.get(nombre="Plancha")
        op.registrar_dotacion(plancha, 2, hora=self.h("12:10:00"))
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:20:00"))
        self.pulsar(PLANCHA, "12:20:00")
        self.pulsar(PLANCHA, "12:21:30")   # 90 s por unidad con 2 personas
        cmp_ = servicios.comparar_dotacion()
        self.assertEqual(len(cmp_), 1)
        c = cmp_[0]
        self.assertEqual((c["estacion"], c["dotacion_anterior"], c["dotacion_nueva"]), ("Plancha", 1, 2))
        self.assertEqual((c["antes"]["n"], c["antes"]["segundos_por_unidad"]), (1, 180))
        self.assertEqual((c["despues"]["n"], c["despues"]["segundos_por_unidad"]), (1, 90))
        self.assertEqual(c["variacion_porcentual"], -50.0)
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(len(enc.get("/api/reportes/recomendaciones/?fecha=" + self.fecha).data["dotacion"]), 1)

    def test_rnf06_los_reportes_no_contienen_datos_de_trabajadores(self):
        self.escenario()
        enc = self.login("encargado", "Encargado.2026!")
        for url in (f"/api/reportes/recomendaciones/?fecha={self.fecha}", f"/api/reportes/comparacion/?fecha={self.fecha}",
                    f"/api/reportes/estadisticas/?medida=en_estacion&por=estacion&fecha={self.fecha}",
                    f"/api/reportes/acumulacion/?fecha={self.fecha}"):
            texto = json.dumps(enc.get(url).data, default=str).lower()
            for prohibido in ("usuario", "trabajador", "operario", "password", '"nombre": "pantalla"'):
                self.assertNotIn(prohibido, texto, url)


class ComparacionTest(BaseEscenario):
    def test_rf15_desviacion_y_semaforo_de_los_tiempos(self):
        self.escenario()
        enc = self.login("encargado", "Encargado.2026!")
        res = enc.get("/api/reportes/comparacion/?fecha=" + self.fecha).data
        filas = {f["tarea"]: f for f in res["tiempos"]["por_tarea"]}
        carne = filas["Cocinar carne"]   # real (180 + 120) / 2 = 150 frente a 180 esperados
        self.assertEqual((carne["real"], carne["esperado"], carne["absoluta"], carne["porcentual"], carne["semaforo"]),
                         (150, 180, -30, -16.7, "VERDE"))  # terminar antes de lo esperado no es un atraso
        armar = filas["Armar hamburguesa"]   # real (120 + 180) / 2 = 150 frente a 120: exactamente +25 %
        self.assertEqual((armar["absoluta"], armar["porcentual"], armar["semaforo"]), (30, 25.0, "AMARILLO"))
        self.assertEqual(filas["Despachar"]["semaforo"], "VERDE")
        por_estacion = {f["estacion"]: f for f in res["tiempos"]["por_estacion"]}
        self.assertEqual(por_estacion["Armado"]["semaforo"], "AMARILLO")
        self.assertEqual(res["tiempos"]["por_franja"][0]["tipo_franja"], "PUNTA")

    def test_rf15_los_rangos_del_semaforo_se_cambian_sin_modificar_codigo(self):
        self.escenario()
        admin = self.login("admin", "Admin.2026!")
        r = admin.put("/api/configuracion/", {"semaforo_verde": 0.30, "semaforo_amarillo": 0.60}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        res = admin.get("/api/reportes/comparacion/?fecha=" + self.fecha).data
        armar = next(f for f in res["tiempos"]["por_tarea"] if f["tarea"] == "Armar hamburguesa")
        self.assertEqual(armar["semaforo"], "VERDE")   # +25 % ahora cae dentro del verde (≤ 30 %)
        self.assertEqual(res["semaforo"], {"verde": 0.30, "amarillo": 0.60})

    def test_rf11_el_semaforo_en_vivo_usa_los_rangos_configurados(self):
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:00"))
        self.pulsar(PLANCHA, "12:00:00")
        lote = op.en_curso(Estacion.objects.get(nombre="Plancha"))
        # 220 s sobre 180 s esperados: +22 % → amarillo; con el verde en 30 % pasa a verde.
        ahora = self.h("12:03:40")
        self.assertEqual(op.estado_semaforo(lote, ahora)["color"], "AMARILLO")
        ajustes.guardar({"semaforo_verde": 0.30, "semaforo_amarillo": 0.60})
        self.assertEqual(op.estado_semaforo(lote, ahora)["color"], "VERDE")
        self.assertEqual(op.estado_semaforo(lote, self.h("12:08:00"))["color"], "ROJO")  # 480 s: +167 %

    def test_configuracion_validacion_y_permisos(self):
        admin = self.login("admin", "Admin.2026!")
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(enc.get("/api/configuracion/").status_code, 200)
        self.assertEqual(enc.put("/api/configuracion/", {"semaforo_verde": 0.2}, format="json").status_code, 403)
        for malo in ({"semaforo_verde": 0.5, "semaforo_amarillo": 0.2}, {"semaforo_verde": "x"},
                     {"umbral_utilizacion": 0}, {"incremento": -1}, {"otro": 1}):
            self.assertEqual(admin.put("/api/configuracion/", malo, format="json").status_code, 400, malo)
        self.assertEqual(ajustes.obtener()["semaforo_verde"], 0.10)  # nada se guardó

    def test_ajustes_con_archivo_danado_vuelven_a_los_valores_por_defecto(self):
        with open(os.environ["SHIFTOPS_AJUSTES"], "w") as f:
            f.write("{no es json")
        self.assertEqual(ajustes.obtener()["semaforo_amarillo"], 0.25)

    def _tandas_del_dia(self, cuantas):
        LineaBaseProyeccion.objects.update_or_create(
            insumo=Insumo.objects.get(codigo="PAP-01"), franja_horaria="12:00-12:59",
            defaults={"insumo_proyectado": 230, "inventario_entregado": 12})
        for i in range(cuantas):
            self.pulsar(FREIDORA, f"12:{i * 3:02d}:00")
            self.pulsar(FREIDORA, f"12:{i * 3 + 2:02d}:00")

    def test_rf15_rf18_tandas_producidas_inventario_y_saldo(self):
        self._tandas_del_dia(5)  # 5 de las 6 tandas planificadas
        procesar_mermas(self.h("12:30:00"))  # lo almacenado entre 12:02 y 12:14 ya venció (caducidad: 7 min)
        res = servicios.comparacion(self.fecha)
        t = next(f for f in res["tandas"] if f["franja"] == "12:00-12:59")
        self.assertEqual((t["planificadas"], t["iniciadas"], t["producidas"]), (6, 5, 5))
        self.assertEqual((t["absoluta"], t["porcentual"], t["semaforo"]), (-1, -16.7, "AMARILLO"))
        i = next(f for f in res["inventario"] if f["franja"] == "12:00-12:59")
        # 5 tandas × 2 bolsas por parada = 10 bolsas utilizadas de las 12 entregadas: sobran 2.
        self.assertEqual((i["entregado"], i["utilizado"], i["saldo"], i["situacion"]), (12, 10, 2, "SOBRANTE"))
        self.assertEqual((i["absoluta"], i["porcentual"], i["semaforo"]), (-2, -16.7, "AMARILLO"))
        # Merma por caducidad: 5 tandas × 50 porciones = 250 porciones = 10 bolsas.
        self.assertEqual((i["merma_porciones"], i["merma_bolsas"]), (250, 10.0))

    def test_rf18_ejemplo_del_informe_12_entregadas_11_utilizadas_deja_1_sobrante(self):
        self.assertEqual(calculos.saldo_inventario(12, 11), 1)
        self.assertEqual(calculos.saldo_inventario(10, 12), -2)  # faltante

    def test_las_franjas_futuras_o_en_curso_no_tienen_semaforo(self):
        LineaBaseProyeccion.objects.update_or_create(
            insumo=Insumo.objects.get(codigo="PAP-01"), franja_horaria="12:00-12:59",
            defaults={"insumo_proyectado": 230, "inventario_entregado": 12})
        res = servicios.comparacion(self.fecha, ahora=self.h("11:00:00"))   # «ahora» antes de la franja
        t = next(f for f in res["tandas"] if f["franja"] == "12:00-12:59")
        self.assertEqual((t["estado"], t["semaforo"]), ("FUTURA", "GRIS"))
        res = servicios.comparacion(self.fecha, ahora=self.h("12:30:00"))
        t = next(f for f in res["tandas"] if f["franja"] == "12:00-12:59")
        self.assertEqual((t["estado"], t["semaforo"]), ("EN_CURSO", "GRIS"))

    def test_csv_de_la_comparacion_por_seccion(self):
        self.escenario()
        self._tandas_del_dia(2)
        admin = self.login("admin", "Admin.2026!")
        for seccion, columna in (("tiempos", "semaforo"), ("tandas", "planificadas"), ("inventario", "saldo")):
            r = admin.get(f"/api/reportes/comparacion/?fecha={self.fecha}&formato=csv&seccion={seccion}")
            self.assertEqual(r.status_code, 200, seccion)
            filas = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
            self.assertTrue(filas and columna in filas[0], seccion)
        self.assertEqual(admin.get(f"/api/reportes/comparacion/?formato=csv&seccion=otra").status_code, 400)

    def test_el_resumen_estadistico_se_guarda_por_estacion_y_franja(self):
        self.escenario()
        from .models import ResumenEstadistico
        admin = self.login("admin", "Admin.2026!")
        r = admin.post("/api/analisis/generar-resumen/?fecha=" + self.fecha, {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        resumen = ResumenEstadistico.objects.get(estacion__nombre="Plancha", franja_horaria="12:00-12:59")
        self.assertEqual(resumen.promedio_tiempo, 150)
        self.assertAlmostEqual(resumen.porcentaje_utilizacion, 8.3, places=1)
        admin.post("/api/analisis/generar-resumen/?fecha=" + self.fecha, {}, format="json")
        self.assertEqual(ResumenEstadistico.objects.filter(estacion__nombre="Plancha").count(), 1)  # no se duplica


class FiltroPorOrigenTest(BaseEscenario):
    """Los reportes se pueden limitar a las órdenes del POS real o a las simuladas (demo)."""

    def setUp(self):
        super().setUp()
        self.escenario()  # las dos órdenes del escenario nacen como SIMULADA
        Orden.objects.filter(pk=self.o2.pk).update(origen="POS")  # la orden 2 pasa a ser del POS

    def _n(self, origen, medida="orden_entrega", por="tipo_franja"):
        q = f"&origen={origen}" if origen else ""
        enc = self.login("encargado", "Encargado.2026!")
        r = enc.get(f"/api/reportes/estadisticas/?medida={medida}&por={por}&fecha={self.fecha}{q}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.data["filas"][0] if r.data["filas"] else None

    def test_sin_filtro_incluye_ambos_origenes(self):
        self.assertEqual(self._n(None)["n"], 2)
        self.assertEqual(self._n("TODAS")["n"], 2)

    def test_solo_pos_y_solo_simuladas(self):
        pos, sim = self._n("POS"), self._n("SIMULADA")
        self.assertEqual((pos["n"], pos["promedio"]), (1, 630))   # orden 2: 630 s
        self.assertEqual((sim["n"], sim["promedio"]), (1, 480))   # orden 1: 480 s

    def test_el_filtro_alcanza_a_los_tiempos_de_los_lotes_y_a_la_acumulacion(self):
        f = self._n("POS", "en_estacion", "estacion")
        self.assertEqual(f["n"], 1)
        enc = self.login("encargado", "Encargado.2026!")
        plancha = next(e for e in enc.get(f"/api/reportes/acumulacion/?fecha={self.fecha}&origen=POS").data["estaciones"]
                       if e["estacion"] == "Plancha")["franjas"]
        self.assertEqual(plancha[0]["maximo"], 1)  # solo la orden 2 esperaba

    def test_el_filtro_alcanza_a_la_comparacion(self):
        enc = self.login("encargado", "Encargado.2026!")
        res = enc.get(f"/api/reportes/comparacion/?fecha={self.fecha}&origen=POS").data
        carne = next(f for f in res["tiempos"]["por_tarea"] if f["tarea"] == "Cocinar carne")
        self.assertEqual((carne["n"], carne["real"]), (1, 120))  # solo el lote de la orden 2

    def test_origen_invalido_es_400_y_no_deja_el_filtro_pegado(self):
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(enc.get(f"/api/reportes/estadisticas/?origen=XX").status_code, 400)
        self.assertEqual(self._n(None)["n"], 2)  # la solicitud siguiente no hereda el filtro

    def test_las_tandas_nunca_cuentan_como_ordenes(self):
        for o in (None, "POS", "SIMULADA"):
            f = self._n(o, "orden_entrega", "producto")
            self.assertNotEqual(f["grupo"], "Papas fritas")

    def test_la_recomendacion_y_el_resumen_guardado_tambien_se_filtran(self):
        from .models import ResumenEstadistico
        enc = self.login("encargado", "Encargado.2026!")
        todas = {f["estacion"]: f for f in enc.get(f"/api/reportes/recomendaciones/?fecha={self.fecha}").data["filas"]}
        solo_pos = {f["estacion"]: f for f in enc.get(
            f"/api/reportes/recomendaciones/?fecha={self.fecha}&origen=POS").data["filas"]}
        self.assertEqual(todas["Plancha"]["lotes"], 2)
        self.assertEqual(solo_pos["Plancha"]["lotes"], 1)                 # solo el lote de la orden 2
        self.assertEqual(solo_pos["Plancha"]["espera_promedio"], 215.0)   # su espera en cola
        self.assertAlmostEqual(solo_pos["Plancha"]["utilizacion"], 3.3, places=1)  # 120 s de 3600
        admin = self.login("admin", "Admin.2026!")
        r = admin.post(f"/api/analisis/generar-resumen/?fecha={self.fecha}", {"origen": "POS"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        res = ResumenEstadistico.objects.get(estacion__nombre="Plancha", franja_horaria="12:00-12:59")
        self.assertEqual(res.promedio_tiempo, 120)                        # solo el lote del POS
        admin.post(f"/api/analisis/generar-resumen/?fecha={self.fecha}", {}, format="json")
        res.refresh_from_db()
        self.assertEqual(res.promedio_tiempo, 150)                        # sin filtro: ambos
        self.assertEqual(admin.post("/api/analisis/generar-resumen/", {"origen": "XX"}, format="json").status_code, 400)
