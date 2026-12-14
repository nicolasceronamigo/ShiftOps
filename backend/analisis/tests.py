"""Pruebas unitarias de los cálculos (RNF-08). Usan los datos de los casos de la Actividad 6."""
from datetime import datetime, timedelta

from django.test import SimpleTestCase

from . import calculos as c


def h(hms: str) -> datetime:
    return datetime.strptime("2026-12-01 " + hms, "%Y-%m-%d %H:%M:%S")


class TiemposOrdenTest(SimpleTestCase):
    def test_cp07_tres_tiempos(self):
        acts = [
            c.MarcaActividad(1, "Plancha", h("12:00:00"), h("12:01:00"), h("12:04:00"), False),
            c.MarcaActividad(2, "Armado", h("12:04:00"), h("12:05:00"), h("12:07:00"), True),
            c.MarcaActividad(3, "Despacho", h("12:07:00"), h("12:07:30"), h("12:08:30"), True),
        ]
        r = c.tiempos_orden(h("12:00:00"), acts)
        self.assertEqual(r["tiempo_en_cola"], 60)
        self.assertEqual(r["tiempo_operacional"], 450)   # 07:30
        self.assertEqual(r["tiempo_entrega"], 510)       # 08:30
        en_estacion = [a["tiempo_en_estacion"] for a in r["actividades"]]
        self.assertEqual(en_estacion, [180, 120, 60])
        esperas = [a["espera"] for a in r["actividades"]]
        self.assertEqual(esperas, [60, 60, 30])

    def test_orden_incompleta_no_tiene_entrega(self):
        acts = [c.MarcaActividad(1, "Plancha", h("12:00:00"), h("12:01:00"), None, False)]
        r = c.tiempos_orden(h("12:00:00"), acts)
        self.assertEqual(r["tiempo_en_cola"], 60)
        self.assertIsNone(r["tiempo_entrega"])


class SemaforoTest(SimpleTestCase):
    def test_cp11_umbrales(self):
        self.assertEqual(c.semaforo(132, 120), c.VERDE)      # 02:12 = 110 %
        self.assertEqual(c.semaforo(133, 120), c.AMARILLO)
        self.assertEqual(c.semaforo(150, 120), c.AMARILLO)   # 02:30 = 125 %
        self.assertEqual(c.semaforo(151, 120), c.ROJO)
        self.assertEqual(c.semaforo(None, 120), c.GRIS)

    def test_cp15_desviacion(self):
        d = c.desviacion(210, 180)
        self.assertEqual(d["absoluta"], 30)
        self.assertAlmostEqual(d["porcentual"], 16.666, places=2)
        self.assertEqual(c.semaforo(210, 180), c.AMARILLO)


class RutaCriticaTest(SimpleTestCase):
    def test_cp09(self):
        dur = {"plancha": 180, "armado": 120, "freidora": 240, "despacho": 60}
        preds = {"armado": ["plancha"], "despacho": ["armado", "freidora"]}
        est = {"plancha": "Plancha", "armado": "Armado", "freidora": "Freidora", "despacho": "Despacho"}
        r = c.ruta_critica(dur, preds, est)
        self.assertEqual(r["camino"], ["plancha", "armado", "despacho"])
        self.assertEqual(r["total"], 360)
        self.assertAlmostEqual(r["aporte_por_estacion"]["Plancha"], 50.0)
        self.assertAlmostEqual(r["aporte_por_estacion"]["Armado"], 33.333, places=2)

    def test_cp02_ciclo(self):
        with self.assertRaises(c.CicloEnReceta):
            c.orden_topologico(["a", "b", "c"], {"b": ["a"], "c": ["b"], "a": ["c"]})


class LineaBaseTest(SimpleTestCase):
    def test_cp17_bolsas_y_tandas(self):
        self.assertEqual(c.bolsas_y_tandas(230, 0.10, 25, 2), {"bolsas": 11, "tandas": 6})

    def test_division_exacta_no_suma_bolsa(self):
        self.assertEqual(c.bolsas_y_tandas(250, 0.0, 25, 2), {"bolsas": 10, "tandas": 5})

    def test_cp18_saldo(self):
        self.assertEqual(c.saldo_inventario(12, 11), 1)


class EstadisticasTest(SimpleTestCase):
    def test_cp12(self):
        valores = [170, 175, 180, 180, 185, 190, 195, 200, 210, 240]
        e = c.estadisticas(valores)
        self.assertEqual(e["n"], 10)
        self.assertEqual(e["promedio"], 192.5)
        self.assertEqual(e["mediana"], 187.5)
        self.assertEqual(e["minimo"], 170)
        self.assertEqual(e["maximo"], 240)
        self.assertAlmostEqual(e["percentil_90"], 213.0)

    def test_utilizacion(self):
        self.assertEqual(c.utilizacion(3276, 3600), 91.0)
