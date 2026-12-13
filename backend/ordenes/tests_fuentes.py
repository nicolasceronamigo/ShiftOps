"""Fuentes de órdenes (FuenteOrdenes, OrdenesSimuladas, IntegracionPOS) y filtro de órdenes por fecha y origen."""
import os
from datetime import datetime, time, timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from linea_base.models import Insumo, LineaBaseProyeccion
from linea_base.servicios import etiqueta_franja
from recetas.models import Item

from .fuentes import FuenteOrdenes, IntegracionPOS, OrdenesSimuladas
from .models import Orden, OrigenOrden
from .servicios import ErrorOrden, LineaOrden, registrar_orden


class FuentesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        cls.hamburguesa = Item.objects.get(nombre="Hamburguesa")
        cls.papas = Item.objects.get(nombre="Papas fritas")

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c

    def test_la_fuente_abstracta_no_se_instancia(self):
        with self.assertRaises(TypeError):
            FuenteOrdenes()

    def test_ordenes_simuladas_quedan_con_origen_simulada(self):
        ordenes = OrdenesSimuladas(cantidad=3, semilla=7).procesar()
        self.assertEqual(len(ordenes), 3)
        self.assertTrue(all(o.origen == OrigenOrden.SIMULADA and o.detalles.exists() for o in ordenes))

    def test_el_simulador_usa_la_proyeccion_horaria(self):
        ahora = timezone.now()
        fuente = OrdenesSimuladas(ahora=ahora)
        LineaBaseProyeccion.objects.filter(franja_horaria=etiqueta_franja(timezone.localtime(ahora))).delete()
        sin = fuente.pesos()
        LineaBaseProyeccion.objects.create(insumo=Insumo.objects.get(codigo="PAP-01"), insumo_proyectado=300,
                                           franja_horaria=etiqueta_franja(timezone.localtime(ahora)))
        con = fuente.pesos()
        self.assertEqual(sin[self.papas.id], sin[self.hamburguesa.id])
        self.assertEqual(con[self.papas.id], 4.0)                     # 1 + 300/100
        self.assertEqual(con[self.hamburguesa.id], 1.0)

    def test_integracion_pos_traduce_codigos_y_rechaza_desconocidos(self):
        self.assertEqual(IntegracionPOS.traducir_codigo(self.hamburguesa.id), self.hamburguesa)
        with self.assertRaises(ErrorOrden):
            IntegracionPOS.traducir_codigo(99999)
        orden = IntegracionPOS([[{"item": self.hamburguesa.id, "cantidad": 2}]]).procesar()[0]
        self.assertEqual(orden.origen, OrigenOrden.POS)

    def test_api_pos_y_admin(self):
        r = self.login("pos", "Pos.2026!").post("/api/ordenes/", {"items": [{"item": self.papas.id, "cantidad": 1}]},
                                                format="json")
        self.assertEqual((r.status_code, r.data["origen"]), (201, "POS"))
        r = self.login("admin", "Admin.2026!").post("/api/ordenes/", {"items": [{"item": 99999, "cantidad": 1}]},
                                                    format="json")
        self.assertEqual(r.status_code, 400)

    def test_listado_por_fecha_trae_todas_las_ordenes_del_dia_y_filtra_por_origen(self):
        ayer = (timezone.localtime() - timedelta(days=1)).date()
        base = timezone.make_aware(datetime.combine(ayer, time(12, 0)))
        for i in range(55):
            registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=base + timedelta(seconds=i),
                            origen=OrigenOrden.POS if i < 5 else OrigenOrden.SIMULADA)
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)])  # hoy
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(len(enc.get("/api/ordenes/").data), 50)
        self.assertEqual(len(enc.get(f"/api/ordenes/?fecha={ayer.isoformat()}").data), 55)
        self.assertEqual(len(enc.get(f"/api/ordenes/?fecha={ayer.isoformat()}&origen=POS").data), 5)
        self.assertEqual(enc.get("/api/ordenes/?origen=XX").status_code, 400)
        self.assertEqual(Orden.objects.count(), 56)
