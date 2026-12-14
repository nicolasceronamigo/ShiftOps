"""GrafoReceta, AnalizadorProceso, indicadores del período y tiempo por porción de las tandas (RF-17)."""
from recetas.grafo import GrafoReceta
from recetas.models import Franja, Item
from linea_base.models import Insumo, LineaBaseProyeccion
from linea_base.tandas import Tanda
from ordenes.models import Orden

from . import servicios
from .analizador import AnalizadorProceso
from .tests_servicios import FREIDORA, BaseEscenario


class GrafoRecetaTest(BaseEscenario):
    def test_ruta_critica_orden_y_ciclos(self):
        g = GrafoReceta(Item.objects.get(nombre="Hamburguesa"))
        nombres = {p.id: p.tarea.nombre for p in g.pasos}
        self.assertEqual([nombres[i] for i in g.orden_ejecucion()], ["Cocinar carne", "Armar hamburguesa", "Despachar"])
        self.assertEqual((g.ruta_critica(Franja.PUNTA)["total"], g.ruta_critica(Franja.VALLE)["total"]), (360, 310))
        self.assertTrue(g.validar_ciclos())
        primero, ultimo = g.orden_ejecucion()[0], g.orden_ejecucion()[-1]
        self.assertFalse(g.validar_ciclos((primero, ultimo)))   # carne después de despachar: ciclo


class AnalizadorTest(BaseEscenario):
    def setUp(self):
        super().setUp()
        self.escenario()
        Orden.objects.filter(pk=self.o2.pk).update(origen="POS")
        self.rango = servicios.rango_de_fecha(self.fecha)

    def test_el_analizador_entrega_lo_mismo_que_los_servicios(self):
        a = AnalizadorProceso(self.rango)
        self.assertEqual(a.estadisticas("orden_entrega", "tipo_franja")["filas"][0]["n"], 2)
        self.assertEqual(AnalizadorProceso(self.rango, "POS").estadisticas("orden_entrega", "tipo_franja")
                         ["filas"][0]["n"], 1)
        self.assertEqual(a.desviacion(150, 120)["porcentual"], 25.0)
        self.assertEqual(a.ruta_critica(self.o1)["real"]["total"], 480)

    def test_indicadores_del_periodo(self):
        ind = AnalizadorProceso(self.rango).indicadores()
        self.assertEqual((ind["ordenes"], ind["ordenes_en_curso"], ind["ordenes_completas"]), (2, 0, 2))
        self.assertEqual(ind["tiempo_en_cola"]["real"], (60 + 215) / 2)
        self.assertEqual(ind["tiempo_entrega"]["real"], (480 + 630) / 2)
        self.assertEqual(ind["tiempo_entrega"]["esperado"], 360)          # ruta crítica esperada en punta
        self.assertEqual(ind["tiempo_entrega"]["semaforo"], "ROJO")      # +54 %
        self.assertFalse(ind["en_vivo"])
        enc = self.login("encargado", "Encargado.2026!")
        r = enc.get(f"/api/reportes/indicadores/?fecha={self.fecha}&origen=POS").data
        self.assertEqual((r["ordenes"], r["tiempo_entrega"]["real"]), (1, 630))
        self.assertEqual(self.login("pantalla", "Pantalla.2026!").get("/api/reportes/indicadores/").status_code, 403)


class TiempoPorPorcionTest(BaseEscenario):
    def test_tanda_dividida_por_sus_porciones(self):
        self.assertEqual(Tanda("PAP-01", "12:00-12:59", 50, None, 240).tiempo_por_porcion(), 4.8)
        self.assertIsNone(Tanda("PAP-01", "12:00-12:59", 50).tiempo_por_porcion())

    def test_rf17_real_y_esperado_en_la_comparacion_y_en_la_vista_1(self):
        LineaBaseProyeccion.objects.update_or_create(
            insumo=Insumo.objects.get(codigo="PAP-01"), franja_horaria="12:00-12:59",
            defaults={"insumo_proyectado": 230, "inventario_entregado": 12})
        for ini, fin in (("12:00:00", "12:02:00"), ("12:05:00", "12:08:00")):   # 120 s y 180 s
            self.pulsar(FREIDORA, ini)
            self.pulsar(FREIDORA, fin)
        t = next(f for f in servicios.comparacion(self.fecha)["tandas"] if f["franja"] == "12:00-12:59")
        self.assertEqual((t["porciones_por_tanda"], t["duracion_tanda_real"], t["segundos_por_porcion_real"]),
                         (50, 150, 3.0))
        self.assertEqual((t["duracion_tanda_esperada"], t["segundos_por_porcion_esperado"]), (240, 4.8))
        admin = self.login("admin", "Admin.2026!")
        filas = {f["franja"]: f for f in admin.get("/api/linea-base/bolsas-tandas/").data["filas"]}
        self.assertEqual((filas["12:00-12:59"]["duracion_tanda_esperada"],
                          filas["12:00-12:59"]["segundos_por_porcion_esperado"]), (240, 4.8))   # punta
        self.assertEqual(filas["16:00-16:59"]["segundos_por_porcion_esperado"], 4.2)          # valle: 210 / 50
        csv = admin.get(f"/api/reportes/comparacion/?fecha={self.fecha}&formato=csv&seccion=tandas").content.decode()
        self.assertIn("porcion_real_s", csv.splitlines()[0])
