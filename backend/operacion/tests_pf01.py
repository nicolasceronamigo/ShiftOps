"""Plan de prueba funcional PF-01 del Informe 2 (Tablas 12 y 13): captura con el botón y cálculo de tiempos.

Reproduce exactamente los casos CP-01 a CP-05 con la hora del servidor fijada, y prueba los dispositivos de entrada,
las marcas por revisar y el usuario en la bitácora.
"""
import os
from datetime import datetime, time, timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from bitacora.models import BitacoraEvento, TipoEvento
from ordenes.servicios import LineaOrden, registrar_orden
from recetas.models import Item

from . import servicios
from .dispositivos import BotonInalambrico, DispositivoEntrada, TecladoSimulado, dispositivo_para
from .models import ActividadTarea, Estacion, EstadoTarea


class BasePF01(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        cls.hamburguesa = Item.objects.get(nombre="Hamburguesa")

    def setUp(self):
        self.dia = (timezone.localtime() - timedelta(days=1)).date()

    def h(self, hms):
        hh, mm, ss = (int(x) for x in hms.split(":"))
        return timezone.make_aware(datetime.combine(self.dia, time(hh, mm, ss)))

    def lote(self, orden, tarea):
        return ActividadTarea.objects.get(detalle_item_orden__orden=orden, tarea_item__tarea__nombre=tarea)

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c


class PF01Test(BasePF01):
    def test_cp01_a_cp05_segun_el_plan_de_prueba(self):
        t1 = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.h("12:00:00"))
        # CP-01: Plancha sin lote en curso; tecla 2 a las 12:01:00 inicia «Cocinar carne × 1» de T1.
        r = TecladoSimulado("2").procesar_pulsacion(self.h("12:01:00"))
        self.assertEqual(r["accion"], "INICIO")
        carne = self.lote(t1, "Cocinar carne")
        self.assertEqual((carne.estado, carne.hora_inicio), (EstadoTarea.EN_CURSO, self.h("12:01:00")))
        self.assertTrue(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.INICIO, actividad_tarea=carne).exists())
        # CP-02: T2 (2 hamburguesas) a las 12:02:00 genera un solo lote «Cocinar carne × 2» que queda en cola.
        t2 = registrar_orden([LineaOrden(self.hamburguesa.id, 2)], hora_llegada=self.h("12:02:00"))
        carne2 = self.lote(t2, "Cocinar carne")
        self.assertEqual((carne2.cantidad_unidades, carne2.estado), (2, EstadoTarea.EN_COLA))
        self.assertEqual(servicios.en_curso(Estacion.objects.get(nombre="Plancha")).id, carne.id)
        # CP-03: tecla 2 a las 12:04:00 termina el lote de T1 y libera «Armar hamburguesa × 1».
        self.assertEqual(TecladoSimulado("2").procesar_pulsacion(self.h("12:04:00"))["accion"], "TERMINO")
        armar = self.lote(t1, "Armar hamburguesa")
        self.assertEqual((armar.estado, armar.hora_inicio_espera), (EstadoTarea.EN_COLA, self.h("12:04:00")))
        # CP-04: tecla 4 (Despacho) con la cola vacía: «sin tarea», ningún lote cambia.
        antes = list(ActividadTarea.objects.values_list("id", "hora_inicio", "hora_fin"))
        self.assertEqual(TecladoSimulado("4").procesar_pulsacion(self.h("12:04:30"))["accion"], "SIN_TAREA")
        self.assertEqual(list(ActividadTarea.objects.values_list("id", "hora_inicio", "hora_fin")), antes)
        self.assertTrue(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.SIN_TAREA, tecla="4").exists())
        # CP-05: Armado 12:05:00–12:07:00; Despacho 12:07:30–12:08:30.
        for tecla, hms in (("3", "12:05:00"), ("3", "12:07:00"), ("4", "12:07:30"), ("4", "12:08:30")):
            TecladoSimulado(tecla).procesar_pulsacion(self.h(hms))
        armar.refresh_from_db()
        despacho = self.lote(t1, "Despachar")
        carne.refresh_from_db()
        t1.refresh_from_db()
        self.assertEqual(t1.tiempo_en_cola(), 60)                                     # 01:00
        self.assertEqual((carne.tiempo_en_estacion(), armar.tiempo_en_estacion(), despacho.tiempo_en_estacion()),
                         (180, 120, 60))                                             # 03:00, 02:00, 01:00
        self.assertEqual((armar.espera(), despacho.espera()), (60, 30))              # 01:00 y 00:30
        self.assertEqual(t1.tiempo_entrega(), 510)                                    # 08:30
        self.assertTrue(t1.esta_lista())
        enc = self.login("encargado", "Encargado.2026!")
        tiempos = enc.get(f"/api/ordenes/{t1.id}/").data["tiempos"]
        self.assertEqual((tiempos["tiempo_en_cola"], tiempos["tiempo_operacional"], tiempos["tiempo_entrega"]),
                         (60, 450, 510))                                              # 01:00, 07:30, 08:30


class DispositivosTest(BasePF01):
    def test_la_clase_abstracta_no_se_instancia(self):
        with self.assertRaises(TypeError):
            DispositivoEntrada("1")

    def test_el_boton_real_envia_f1_a_f6_y_equivale_a_las_teclas(self):
        self.assertEqual(BotonInalambrico("F2").tecla_asignada, "2")
        self.assertIsInstance(dispositivo_para("F3"), BotonInalambrico)
        self.assertIsInstance(dispositivo_para("3"), TecladoSimulado)
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        r = self.login("pantalla", "Pantalla.2026!").post("/api/pulsaciones/", {"tecla": "F2"}, format="json")
        self.assertEqual((r.data["accion"], r.data["dispositivo"]), ("INICIO", "BotonInalambrico"))
        self.assertEqual(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.INICIO).first().tecla, "2")

    def test_la_estacion_procesa_un_lote_a_la_vez(self):
        plancha = Estacion.objects.get(nombre="Plancha")
        self.assertTrue(plancha.esta_disponible())
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        TecladoSimulado("2").procesar_pulsacion()
        self.assertFalse(plancha.esta_disponible())


class MarcasYBitacoraTest(BasePF01):
    def test_marcas_por_revisar_lote_abierto_y_pulsacion_doble(self):
        ahora = timezone.now()
        o1 = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=ahora - timedelta(minutes=30))
        TecladoSimulado("2").procesar_pulsacion(ahora - timedelta(minutes=29))   # Plancha abierta 29 min (> 3 × 180 s)
        registrar_orden([LineaOrden(Item.objects.get(nombre="Papas fritas").id, 1)],
                        hora_llegada=ahora - timedelta(minutes=5))
        TecladoSimulado("1").procesar_pulsacion(ahora - timedelta(seconds=60))
        TecladoSimulado("1").procesar_pulsacion(ahora - timedelta(seconds=58))   # 2 s: pulsación doble
        marcas = {m["tipo"]: m for m in servicios.marcas_por_revisar(ahora)}
        self.assertEqual(set(marcas), {"ABIERTA", "DOBLE"})
        self.assertEqual(marcas["ABIERTA"]["lote"], self.lote(o1, "Cocinar carne").id)
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(len(enc.get("/api/marcas-revisar/").data["marcas"]), 2)
        self.assertEqual(self.login("pantalla", "Pantalla.2026!").get("/api/marcas-revisar/").status_code, 403)
        # Al corregir, la marca deja de aparecer y la corrección queda con el usuario que la hizo.
        r = enc.post(f"/api/actividades/{marcas['ABIERTA']['lote']}/corregir/",
                     {"campo": "hora_fin", "nueva_hora": (ahora - timedelta(minutes=26)).isoformat(),
                      "motivo": "Operario olvidó terminar"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([m["tipo"] for m in enc.get("/api/marcas-revisar/").data["marcas"]], ["DOBLE"])
        ev = BitacoraEvento.objects.get(tipo_evento=TipoEvento.CORRECCION)
        self.assertEqual(ev.usuario.nombre, "encargado")
        self.assertEqual(enc.get("/api/bitacora/?limit=5").data["results"][0]["usuario_nombre"], "encargado")
        tipos = {e["tipo_evento"] for e in enc.get("/api/bitacora/?tipo=CORRECCION,DOTACION").data}
        self.assertEqual(tipos, {"CORRECCION"})

    def test_la_dotacion_guarda_el_usuario_y_las_pulsaciones_no(self):
        enc = self.login("encargado", "Encargado.2026!")
        plancha = Estacion.objects.get(nombre="Plancha")
        self.assertEqual(enc.post(f"/api/estaciones/{plancha.id}/dotacion/", {"capacidad_personal": 2},
                                  format="json").status_code, 200)
        self.assertEqual(BitacoraEvento.objects.get(tipo_evento=TipoEvento.DOTACION).usuario.nombre, "encargado")
        self.login("pantalla", "Pantalla.2026!").post("/api/pulsaciones/", {"tecla": "4"}, format="json")
        self.assertIsNone(BitacoraEvento.objects.get(tipo_evento=TipoEvento.SIN_TAREA).usuario)  # RNF-06
