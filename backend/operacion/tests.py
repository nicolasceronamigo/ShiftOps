"""Pruebas de la operación y de la API, basadas en los casos de prueba de la Actividad 6."""
import os
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from bitacora.models import BitacoraEvento, TipoEvento
from holding.models import ItemAlmacenado, Merma
from holding.servicios import procesar_mermas
from ordenes.servicios import LineaOrden, registrar_orden
from recetas.models import Item

from . import servicios
from .models import ActividadTarea, EstadoTarea, Estacion

PLANCHA, ARMADO, DESPACHO = "2", "3", "4"


class BaseDemo(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        cls.hamburguesa = Item.objects.get(nombre="Hamburguesa")
        cls.papas = Item.objects.get(nombre="Papas fritas")

    def lote(self, orden, tarea):
        return ActividadTarea.objects.get(detalle_item_orden__orden=orden, tarea_item__tarea__nombre=tarea)


class FlujoBotonTest(BaseDemo):
    def setUp(self):
        self.t0 = timezone.now().replace(microsecond=0)
        self.orden = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.t0)

    def test_cp01_desglose_en_lotes(self):
        lotes = ActividadTarea.objects.filter(detalle_item_orden__orden=self.orden)
        self.assertEqual(lotes.count(), 3)
        self.assertEqual(self.lote(self.orden, "Cocinar carne").estado, EstadoTarea.EN_COLA)
        self.assertEqual(self.lote(self.orden, "Armar hamburguesa").estado, EstadoTarea.BLOQUEADA)

    def test_cp04_cp05_boton_inicia_termina_y_libera(self):
        r = servicios.procesar_pulsacion(PLANCHA, self.t0 + timedelta(minutes=1))
        self.assertEqual(r["accion"], "INICIO")
        carne = self.lote(self.orden, "Cocinar carne")
        self.assertEqual(carne.estado, EstadoTarea.EN_CURSO)
        fin = self.t0 + timedelta(minutes=4)
        r = servicios.procesar_pulsacion(PLANCHA, fin)
        self.assertEqual(r["accion"], "TERMINO")
        armar = self.lote(self.orden, "Armar hamburguesa")
        self.assertEqual(armar.estado, EstadoTarea.EN_COLA)
        self.assertEqual(armar.hora_inicio_espera, fin)
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.hora_inicio_cola, self.t0 + timedelta(minutes=1))

    def test_cp04_pulsacion_sin_tarea_no_modifica_datos(self):
        antes = list(ActividadTarea.objects.values_list("hora_inicio", "hora_fin"))
        r = servicios.procesar_pulsacion(DESPACHO)
        self.assertEqual(r["accion"], "SIN_TAREA")
        self.assertEqual(list(ActividadTarea.objects.values_list("hora_inicio", "hora_fin")), antes)
        self.assertTrue(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.SIN_TAREA).exists())

    def test_una_tarea_a_la_vez_por_estacion(self):
        otra = registrar_orden([LineaOrden(self.hamburguesa.id, 2)], hora_llegada=self.t0 + timedelta(seconds=5))
        servicios.procesar_pulsacion(PLANCHA)
        plancha = Estacion.objects.get(nombre="Plancha")
        en_curso = ActividadTarea.objects.filter(estacion=plancha, hora_inicio__isnull=False, hora_fin__isnull=True)
        self.assertEqual(en_curso.count(), 1)
        # Se atiende primero el lote que quedó disponible antes (FIFO).
        self.assertEqual(en_curso.get().detalle_item_orden.orden, self.orden)
        self.assertEqual(self.lote(otra, "Cocinar carne").estado, EstadoTarea.EN_COLA)

    def test_cp07_orden_completa_registra_entrega(self):
        t = self.t0
        for tecla, minuto in [(PLANCHA, 1), (PLANCHA, 4), (ARMADO, 5), (ARMADO, 7), (DESPACHO, 7.5), (DESPACHO, 8.5)]:
            servicios.procesar_pulsacion(tecla, t + timedelta(minutes=minuto))
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.hora_entrega, t + timedelta(minutes=8.5))

    def test_tecla_desconocida(self):
        r = servicios.procesar_pulsacion("9")
        self.assertEqual(r["accion"], "TECLA_DESCONOCIDA")


class LotesYHoldingTest(BaseDemo):
    def test_cp04_tres_iguales_un_lote(self):
        orden = registrar_orden([LineaOrden(self.hamburguesa.id, 3)])
        self.assertEqual(self.lote(orden, "Cocinar carne").cantidad_unidades, 3)
        self.assertEqual(ActividadTarea.objects.filter(detalle_item_orden__orden=orden,
                                                       tarea_item__tarea__nombre="Cocinar carne").count(), 1)

    def test_item_inactivo_no_recibe_ordenes(self):
        self.papas.activo = False
        self.papas.save()
        from ordenes.servicios import ErrorOrden
        with self.assertRaises(ErrorOrden):
            registrar_orden([LineaOrden(self.papas.id, 1)])

    def test_estacion_inactiva_no_procesa_pulsaciones(self):
        Estacion.objects.filter(nombre="Plancha").update(activo=False)
        self.assertEqual(servicios.procesar_pulsacion(PLANCHA)["accion"], "TECLA_DESCONOCIDA")

    def test_holding_completo_solo_despacha(self):
        ahora = timezone.now()
        ItemAlmacenado.objects.create(item=self.papas, cantidad_disponible=2, hora_almacenado=ahora,
                                      hora_merma=ahora + timedelta(minutes=7))
        orden = registrar_orden([LineaOrden(self.papas.id, 2)], hora_llegada=ahora)
        lotes = ActividadTarea.objects.filter(detalle_item_orden__orden=orden)
        self.assertEqual([l.tarea_item.tarea.nombre for l in lotes], ["Despachar"])
        self.assertEqual(lotes[0].estado, EstadoTarea.EN_COLA)
        self.assertEqual(ItemAlmacenado.objects.get().cantidad_disponible, 0)

    def test_holding_vencido_va_a_merma(self):
        ahora = timezone.now()
        ItemAlmacenado.objects.create(item=self.papas, cantidad_disponible=3, hora_almacenado=ahora - timedelta(minutes=10),
                                      hora_merma=ahora - timedelta(minutes=3))
        self.assertEqual(procesar_mermas(ahora), 3)
        self.assertEqual(Merma.objects.get().cantidad, 3)


class CorreccionTest(BaseDemo):
    def test_cp06_correccion_con_motivo(self):
        t0 = timezone.now().replace(microsecond=0)
        orden = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=t0)
        servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=1))
        servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=4))
        carne = self.lote(orden, "Cocinar carne")
        nueva = t0 + timedelta(minutes=3, seconds=30)
        servicios.corregir_marca(carne.id, "hora_fin", nueva, "botón presionado tarde", hora=t0 + timedelta(minutes=10))
        carne.refresh_from_db()
        self.assertEqual(carne.hora_fin, nueva)
        ev = BitacoraEvento.objects.get(tipo_evento=TipoEvento.CORRECCION)
        self.assertIn("botón presionado tarde", ev.motivo_correccion)
        self.assertTrue(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.TERMINO, actividad_tarea=carne).exists())
        with self.assertRaises(servicios.ErrorCorreccion):
            servicios.corregir_marca(carne.id, "hora_fin", nueva, "  ", hora=t0 + timedelta(minutes=10))

    def test_bitacora_solo_insercion(self):
        ev = BitacoraEvento.objects.create(tipo_evento=TipoEvento.SIN_TAREA, hora_servidor=timezone.now())
        with self.assertRaises(PermissionError):
            ev.save()
        with self.assertRaises(PermissionError):
            ev.delete()


class ApiRolesTest(BaseDemo):
    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c

    def test_sin_token_401(self):
        self.assertEqual(APIClient().get("/api/tablero/").status_code, 401)

    def test_login_incorrecto(self):
        r = APIClient().post("/api/auth/login/", {"nombre": "admin", "password": "x"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_cp13_roles(self):
        pantalla = self.login("pantalla", "Pantalla.2026!")
        self.assertEqual(pantalla.get("/api/tablero/").status_code, 200)
        self.assertEqual(pantalla.post("/api/pulsaciones/", {"tecla": "2"}, format="json").status_code, 200)
        self.assertEqual(pantalla.get("/api/ordenes/").status_code, 403)
        self.assertEqual(pantalla.post("/api/actividades/1/corregir/", {}, format="json").status_code, 403)
        encargado = self.login("encargado", "Encargado.2026!")
        self.assertEqual(encargado.get("/api/ordenes/").status_code, 200)
        # RF-02: el encargado define recetas; la pantalla de estación no puede modificarlas.
        self.assertEqual(pantalla.post("/api/items/", {"nombre": "X"}, format="json").status_code, 403)
        self.assertEqual(encargado.post("/api/items/", {"nombre": "X"}, format="json").status_code, 201)
        # Estaciones y botones solo los configura el administrador (RNF-09).
        self.assertEqual(encargado.post("/api/estaciones/", {"nombre": "Y"}, format="json").status_code, 403)

    def test_pos_registra_orden_y_tablero(self):
        pos = self.login("pos", "Pos.2026!")
        r = pos.post("/api/ordenes/", {"items": [{"item": self.hamburguesa.id, "cantidad": 2}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pantalla = self.login("pantalla", "Pantalla.2026!")
        tablero = pantalla.get("/api/tablero/").data
        plancha = next(e for e in tablero["estaciones"] if e["nombre"] == "Plancha")
        self.assertEqual(plancha["proxima_accion"], "INICIAR")
        self.assertEqual(plancha["cola"][0]["cantidad"], 2)

    def test_cp02_dependencia_circular_rechazada(self):
        admin = self.login("admin", "Admin.2026!")
        pasos = admin.get(f"/api/items/{self.hamburguesa.id}/receta/").data["pasos"]
        carne = next(p for p in pasos if p["tarea"] == "Cocinar carne")["tarea_item"]
        despacho = next(p for p in pasos if p["tarea"] == "Despachar")["tarea_item"]
        r = admin.post("/api/dependencias/", {"tarea_item": carne, "tarea_predecesora": despacho}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_cp14_receta_ruta_critica(self):
        admin = self.login("admin", "Admin.2026!")
        r = admin.get(f"/api/items/{self.hamburguesa.id}/receta/?franja=PUNTA").data
        self.assertEqual(r["ruta_critica"]["total"], 360)

    def test_cp17_bolsas_tandas(self):
        enc = self.login("encargado", "Encargado.2026!")
        filas = enc.get("/api/linea-base/bolsas-tandas/?incremento=0.10").data["filas"]
        f = next(x for x in filas if x["franja"] == "12:00-12:59")
        self.assertEqual((f["bolsas"], f["tandas"]), (11, 6))
