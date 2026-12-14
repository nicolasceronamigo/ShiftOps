"""Pruebas de los requerimientos de la operación: lotes (RF-01), colas (RF-03/05), tandas (RF-17), holding (HU-17),
correcciones (RF-06), estaciones y botones (RNF-09) y alertas (RF-11)."""
import os
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from bitacora.models import BitacoraEvento, TipoEvento
from holding.models import ItemAlmacenado, Merma
from holding.servicios import procesar_mermas
from linea_base import servicios as linea_base
from linea_base.models import Insumo, LineaBaseProyeccion
from ordenes.models import Orden, OrigenOrden
from ordenes.servicios import LineaOrden, registrar_orden
from recetas.models import Item

from . import servicios
from .models import ActividadTarea, Boton, EstadoTarea, Estacion

FREIDORA, PLANCHA, ARMADO, DESPACHO = "1", "2", "3", "4"


class BaseDemo(TestCase):
    @classmethod
    def setUpTestData(cls):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
        cls.hamburguesa = Item.objects.get(nombre="Hamburguesa")
        cls.papas = Item.objects.get(nombre="Papas fritas")

    def login(self, nombre, clave):
        c = APIClient()
        r = c.post("/api/auth/login/", {"nombre": nombre, "password": clave}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c.credentials(HTTP_AUTHORIZATION="Token " + r.data["token"])
        return c

    def lotes(self, orden, tarea):
        return list(ActividadTarea.objects.filter(detalle_item_orden__orden=orden, tarea_item__tarea__nombre=tarea)
                    .order_by("id"))


class LotesPorTamanoMaximoTest(BaseDemo):
    """Cada tarea tiene una cantidad máxima por lote (Tarea.Cantidad_lote): las unidades se agrupan en lotes."""

    def test_nueve_hamburguesas_se_dividen_por_tamano_maximo(self):
        orden = registrar_orden([LineaOrden(self.hamburguesa.id, 9)])
        self.assertEqual([l.cantidad_unidades for l in self.lotes(orden, "Cocinar carne")], [4, 4, 1])
        self.assertEqual([l.cantidad_unidades for l in self.lotes(orden, "Armar hamburguesa")], [4, 4, 1])
        # Despachar admite 10 por lote: las 9 unidades salen en un solo lote.
        self.assertEqual([l.cantidad_unidades for l in self.lotes(orden, "Despachar")], [9])

    def test_el_total_de_unidades_se_conserva(self):
        for cantidad in (1, 4, 5, 8, 13, 25):
            orden = registrar_orden([LineaOrden(self.hamburguesa.id, cantidad)])
            for tarea in ("Cocinar carne", "Armar hamburguesa", "Despachar"):
                self.assertEqual(sum(l.cantidad_unidades for l in self.lotes(orden, tarea)), cantidad)

    def test_solo_los_primeros_lotes_estan_disponibles_y_el_paso_siguiente_espera_a_todos(self):
        t0 = timezone.now().replace(microsecond=0)
        orden = registrar_orden([LineaOrden(self.hamburguesa.id, 9)], hora_llegada=t0)
        carne = self.lotes(orden, "Cocinar carne")
        self.assertTrue(all(l.estado == EstadoTarea.EN_COLA for l in carne))
        # Se terminan los dos primeros lotes de carne: «Armar» sigue bloqueado hasta que termine el tercero.
        minuto = 1
        for _ in range(2):
            servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=minuto))
            servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=minuto + 1))
            minuto += 2
        self.assertTrue(all(l.estado == EstadoTarea.BLOQUEADA for l in self.lotes(orden, "Armar hamburguesa")))
        servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=minuto))
        servicios.procesar_pulsacion(PLANCHA, t0 + timedelta(minutes=minuto + 1))
        armar = self.lotes(orden, "Armar hamburguesa")
        self.assertTrue(all(l.estado == EstadoTarea.EN_COLA for l in armar))
        self.assertTrue(all(l.hora_inicio_espera == t0 + timedelta(minutes=minuto + 1) for l in armar))

    def test_orden_con_varios_lotes_registra_entrega_al_terminar_el_ultimo(self):
        t0 = timezone.now().replace(microsecond=0)
        orden = registrar_orden([LineaOrden(self.hamburguesa.id, 5)], hora_llegada=t0)  # carne 4 + 1
        reloj = t0
        for tecla in [PLANCHA] * 4 + [ARMADO] * 4 + [DESPACHO] * 2:
            reloj += timedelta(seconds=30)
            servicios.procesar_pulsacion(tecla, reloj)
            orden.refresh_from_db()
            if tecla != DESPACHO:
                self.assertIsNone(orden.hora_entrega)
        self.assertEqual(orden.hora_entrega, reloj)

    def test_origen_de_la_orden_segun_quien_la_envia(self):
        pos = self.login("pos", "Pos.2026!")
        r = pos.post("/api/ordenes/", {"items": [{"item": self.papas.id, "cantidad": 1}]}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Orden.objects.get(pk=r.data["id"]).origen, OrigenOrden.POS)
        self.assertEqual(registrar_orden([LineaOrden(self.papas.id, 1)]).origen, OrigenOrden.SIMULADA)


class TandasYHoldingTest(BaseDemo):
    """RF-17 y HU-16/HU-17: tandas planificadas en la cola de Freidora; lo producido queda en el holding."""

    def setUp(self):
        self.t0 = timezone.now().replace(microsecond=0)
        self.franja = linea_base.etiqueta_franja(self.t0)
        # 230 unidades con 10 % de incremento: 11 bolsas y 6 tandas (HU-16: «una franja con 6 tandas planificadas»).
        self.papas_insumo = Insumo.objects.get(codigo="PAP-01")
        LineaBaseProyeccion.objects.update_or_create(
            insumo=self.papas_insumo, franja_horaria=self.franja,
            defaults={"insumo_proyectado": 230, "inventario_entregado": 12})

    def test_tandas_planificadas_aparecen_en_la_cola_de_freidora(self):
        tandas = linea_base.tandas_planificadas(self.t0, incremento=0.10)
        t = next(x for x in tandas if x["codigo"] == "PAP-01")
        self.assertEqual((t["planificadas"], t["producidas"], t["pendientes"], t["porciones"]), (6, 0, 6, 50))
        freidora = Estacion.objects.get(nombre="Freidora")
        self.assertEqual(t["estacion"], freidora.id)

    def test_la_tablero_muestra_las_tandas_y_la_proxima_accion_de_freidora(self):
        c = self.login("pantalla", "Pantalla.2026!")
        freidora = next(e for e in c.get("/api/tablero/").data["estaciones"] if e["nombre"] == "Freidora")
        self.assertEqual(freidora["proxima_accion"], "INICIAR")
        self.assertEqual(freidora["cola"], [])
        self.assertTrue(freidora["tandas"])

    def test_boton_inicia_y_termina_una_tanda_y_deja_las_porciones_en_el_holding(self):
        r = servicios.procesar_pulsacion(FREIDORA, self.t0)
        self.assertEqual((r["accion"], r["tanda"]), ("INICIO", True))
        tanda = ActividadTarea.objects.get(pk=r["actividad"])
        self.assertEqual(tanda.cantidad_unidades, 50)  # 25 unidades por bolsa × 2 bolsas por parada
        self.assertEqual(tanda.detalle_item_orden.orden.origen, OrigenOrden.TANDA)
        fin = self.t0 + timedelta(minutes=4)
        r = servicios.procesar_pulsacion(FREIDORA, fin)
        self.assertEqual(r["accion"], "TERMINO")
        almacenado = ItemAlmacenado.objects.get()
        self.assertEqual((almacenado.item, almacenado.cantidad_disponible), (self.papas, 50))
        self.assertEqual(almacenado.hora_almacenado, fin)
        self.assertEqual(almacenado.hora_merma, fin + timedelta(minutes=7))  # caducidad del insumo: 7 min
        self.assertEqual(BitacoraEvento.objects.filter(actividad_tarea=tanda).count(), 2)

    def test_las_tandas_pendientes_bajan_y_se_acaban(self):
        reloj = self.t0
        for n in range(6):
            servicios.procesar_pulsacion(FREIDORA, reloj)
            servicios.procesar_pulsacion(FREIDORA, reloj + timedelta(seconds=10))
            reloj += timedelta(seconds=20)
            t = next(x for x in linea_base.tandas_planificadas(reloj, 0.10) if x["codigo"] == "PAP-01")
            self.assertEqual((t["producidas"], t["pendientes"]), (n + 1, 5 - n))
        self.assertEqual(servicios.procesar_pulsacion(FREIDORA, reloj)["accion"], "SIN_TAREA")

    def test_los_lotes_de_ordenes_tienen_prioridad_sobre_las_tandas(self):
        registrar_orden([LineaOrden(self.papas.id, 2)], hora_llegada=self.t0)
        r = servicios.procesar_pulsacion(FREIDORA, self.t0 + timedelta(seconds=5))
        self.assertEqual((r["accion"], r["tanda"]), ("INICIO", False))

    def test_hu17_la_orden_usa_primero_el_holding(self):
        servicios.procesar_pulsacion(FREIDORA, self.t0)
        fin = self.t0 + timedelta(minutes=3)
        servicios.procesar_pulsacion(FREIDORA, fin)
        orden = registrar_orden([LineaOrden(self.papas.id, 2)], hora_llegada=fin + timedelta(minutes=1))
        lotes = ActividadTarea.objects.filter(detalle_item_orden__orden=orden)
        self.assertEqual([l.tarea_item.tarea.nombre for l in lotes], ["Despachar"])
        self.assertEqual(ItemAlmacenado.objects.get().cantidad_disponible, 48)

    def test_hu17_lo_que_vence_se_registra_como_merma(self):
        servicios.procesar_pulsacion(FREIDORA, self.t0)
        fin = self.t0 + timedelta(minutes=3)
        servicios.procesar_pulsacion(FREIDORA, fin)
        self.assertEqual(procesar_mermas(fin + timedelta(minutes=6)), 0)  # aún no vence
        self.assertEqual(procesar_mermas(fin + timedelta(minutes=8)), 50)
        m = Merma.objects.get()
        self.assertEqual((m.item, m.cantidad), (self.papas, 50))
        self.assertEqual(m.hora_registro, fin + timedelta(minutes=8))
        self.assertEqual(procesar_mermas(fin + timedelta(minutes=9)), 0)  # no se registra dos veces

    def test_las_tandas_no_aparecen_como_ordenes_de_clientes(self):
        servicios.procesar_pulsacion(FREIDORA, self.t0)
        servicios.procesar_pulsacion(FREIDORA, self.t0 + timedelta(minutes=2))
        enc = self.login("encargado", "Encargado.2026!")
        self.assertEqual(enc.get("/api/ordenes/").data, [])

    def test_el_tablero_muestra_el_holding_con_su_hora_limite(self):
        ahora = timezone.now()
        ItemAlmacenado.objects.create(item=self.papas, cantidad_disponible=10, hora_almacenado=ahora,
                                      hora_merma=ahora + timedelta(minutes=5))
        c = self.login("pantalla", "Pantalla.2026!")
        data = c.get("/api/tablero/").data
        self.assertEqual(len(data["holding"]), 1)
        h = data["holding"][0]
        self.assertEqual((h["item"], h["cantidad"]), ("Papas fritas", 10))
        self.assertEqual(h["estacion"], Estacion.objects.get(nombre="Despacho").id)
        self.assertGreater(h["segundos_restantes"], 200)

    def test_el_tablero_procesa_las_mermas_vencidas(self):
        from holding import servicios as hs
        hs._ULTIMO_PROCESO["t"] = None
        ahora = timezone.now()
        ItemAlmacenado.objects.create(item=self.papas, cantidad_disponible=4, hora_almacenado=ahora - timedelta(minutes=9),
                                      hora_merma=ahora - timedelta(minutes=2))
        self.login("pantalla", "Pantalla.2026!").get("/api/tablero/")
        self.assertEqual(Merma.objects.get().cantidad, 4)


class CorreccionesTest(BaseDemo):
    """RF-06: iniciar o terminar manualmente, reabrir y anular duplicados, siempre con motivo."""

    def setUp(self):
        self.t0 = timezone.now().replace(microsecond=0) - timedelta(minutes=30)
        self.orden = registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=self.t0)
        self.carne = self.lotes(self.orden, "Cocinar carne")[0]
        self.ahora = self.t0 + timedelta(minutes=20)

    def corregir(self, lote, campo, hora, motivo="error de captura"):
        return servicios.corregir_marca(lote.id, campo, hora, motivo, hora=self.ahora)

    def test_iniciar_y_terminar_manualmente_un_lote_cuyo_boton_no_se_presiono(self):
        self.corregir(self.carne, "hora_inicio", self.t0 + timedelta(minutes=1))
        self.corregir(self.carne, "hora_fin", self.t0 + timedelta(minutes=4))
        self.carne.refresh_from_db()
        self.assertEqual(self.carne.estado, EstadoTarea.TERMINADA)
        armar = self.lotes(self.orden, "Armar hamburguesa")[0]
        self.assertEqual(armar.estado, EstadoTarea.EN_COLA)
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.hora_inicio_cola, self.t0 + timedelta(minutes=1))

    def test_reabrir_un_lote_terminado_por_error_vuelve_a_bloquear_el_siguiente(self):
        servicios.procesar_pulsacion(PLANCHA, self.t0 + timedelta(minutes=1))
        servicios.procesar_pulsacion(PLANCHA, self.t0 + timedelta(minutes=2))
        self.corregir(self.carne, "hora_fin", None, "se presionó el botón por error")
        self.carne.refresh_from_db()
        self.assertEqual(self.carne.estado, EstadoTarea.EN_CURSO)
        self.assertEqual(self.lotes(self.orden, "Armar hamburguesa")[0].estado, EstadoTarea.BLOQUEADA)

    def test_no_se_puede_reabrir_si_la_tarea_siguiente_ya_comenzo(self):
        for tecla, m in [(PLANCHA, 1), (PLANCHA, 2), (ARMADO, 3)]:
            servicios.procesar_pulsacion(tecla, self.t0 + timedelta(minutes=m))
        with self.assertRaises(servicios.ErrorCorreccion):
            self.corregir(self.carne, "hora_fin", None)

    def test_anular_un_inicio_duplicado_devuelve_el_lote_a_la_cola(self):
        servicios.procesar_pulsacion(PLANCHA, self.t0 + timedelta(minutes=1))
        self.corregir(self.carne, "hora_inicio", None, "pulsación duplicada")
        self.carne.refresh_from_db()
        self.assertEqual(self.carne.estado, EstadoTarea.EN_COLA)
        self.orden.refresh_from_db()
        self.assertIsNone(self.orden.hora_inicio_cola)

    def test_la_entrega_se_recalcula_al_corregir_el_ultimo_termino(self):
        reloj = self.t0
        for tecla in [PLANCHA, PLANCHA, ARMADO, ARMADO, DESPACHO, DESPACHO]:
            reloj += timedelta(minutes=1)
            servicios.procesar_pulsacion(tecla, reloj)
        despacho = self.lotes(self.orden, "Despachar")[0]
        nueva = reloj - timedelta(seconds=20)
        self.corregir(despacho, "hora_fin", nueva)
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.hora_entrega, nueva)

    def test_validaciones(self):
        casos = [
            ("hora_fin", self.t0 + timedelta(minutes=4), "El lote no tiene hora de inicio"),   # fin sin inicio
            ("hora_inicio", self.ahora + timedelta(minutes=5), "futura"),
            ("hora_inicio", self.t0 - timedelta(minutes=1), "anterior a la hora en que el lote quedó disponible"),
            ("hora_otra", self.t0, "Solo se puede corregir"),
        ]
        for campo, hora, texto in casos:
            with self.assertRaisesMessage(servicios.ErrorCorreccion, texto):
                self.corregir(self.carne, campo, hora)
        armar = self.lotes(self.orden, "Armar hamburguesa")[0]  # bloqueado: aún no puede iniciarse
        with self.assertRaisesMessage(servicios.ErrorCorreccion, "aún espera a sus predecesoras"):
            self.corregir(armar, "hora_inicio", self.t0 + timedelta(minutes=2))
        with self.assertRaisesMessage(servicios.ErrorCorreccion, "motivo es obligatorio"):
            self.corregir(self.carne, "hora_inicio", self.t0 + timedelta(minutes=1), motivo=" ")

    def test_la_correccion_conserva_la_marca_original_en_la_bitacora_con_el_usuario(self):
        servicios.procesar_pulsacion(PLANCHA, self.t0 + timedelta(minutes=1))
        enc = self.login("encargado", "Encargado.2026!")
        nueva = (self.t0 + timedelta(minutes=2)).isoformat()
        r = enc.post(f"/api/actividades/{self.carne.id}/corregir/",
                     {"campo": "hora_inicio", "nueva_hora": nueva, "motivo": "se presionó tarde"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        ev = BitacoraEvento.objects.filter(tipo_evento=TipoEvento.CORRECCION).get()
        self.assertIn("se presionó tarde", ev.motivo_correccion)
        self.assertIn("por encargado", ev.motivo_correccion)
        self.assertRegex(ev.motivo_correccion, r"\[hora_inicio: \d\d:\d\d:\d\d → \d\d:\d\d:\d\d")
        # El evento original de INICIO sigue en la bitácora: nada se borra ni se modifica.
        self.assertTrue(BitacoraEvento.objects.filter(tipo_evento=TipoEvento.INICIO,
                                                      actividad_tarea=self.carne).exists())


class EstacionesYBotonesTest(BaseDemo):
    """RNF-09 / HU-18: agregar una estación con su botón sin modificar el código."""

    def test_agregar_estacion_con_boton_y_que_quede_operativa(self):
        admin = self.login("admin", "Admin.2026!")
        r = admin.post("/api/estaciones/", {"nombre": "Ensalada"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        est = r.data["id"]
        self.assertEqual(admin.post("/api/botones/", {"tecla_asignada": "5", "estacion": est}, format="json").status_code, 201)
        pantalla = self.login("pantalla", "Pantalla.2026!")
        nombres = [e["nombre"] for e in pantalla.get("/api/tablero/").data["estaciones"]]
        self.assertIn("Ensalada", nombres)
        self.assertEqual(servicios.procesar_pulsacion("5")["accion"], "SIN_TAREA")

    def test_tecla_repetida_o_fuera_de_rango_se_rechaza(self):
        admin = self.login("admin", "Admin.2026!")
        otra = Estacion.objects.get(nombre="Armado").id
        r = admin.post("/api/botones/", {"tecla_asignada": "1", "estacion": otra}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("ya está asignada", str(r.data))
        for tecla in ("0", "7", "A", ""):
            self.assertEqual(admin.post("/api/botones/", {"tecla_asignada": tecla, "estacion": otra},
                                        format="json").status_code, 400, tecla)

    def test_estacion_inactiva_no_recibe_lotes_ni_pulsaciones_y_conserva_historial(self):
        admin = self.login("admin", "Admin.2026!")
        plancha = Estacion.objects.get(nombre="Plancha")
        r = admin.patch(f"/api/estaciones/{plancha.id}/", {"activo": False}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(servicios.procesar_pulsacion(PLANCHA)["accion"], "TECLA_DESCONOCIDA")
        from ordenes.servicios import ErrorOrden
        with self.assertRaises(ErrorOrden):
            registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        self.assertTrue(Estacion.objects.filter(pk=plancha.pk).exists())

    def test_no_se_desactiva_una_estacion_con_lotes_sin_terminar(self):
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        admin = self.login("admin", "Admin.2026!")
        plancha = Estacion.objects.get(nombre="Plancha")
        r = admin.patch(f"/api/estaciones/{plancha.id}/", {"activo": False}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("sin terminar", str(r.data))

    def test_borrar_algo_con_historial_responde_409_y_no_500(self):
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)])
        admin = self.login("admin", "Admin.2026!")
        r = admin.delete(f"/api/items/{self.hamburguesa.id}/")
        self.assertEqual(r.status_code, 409)
        self.assertIn("inactivo", r.data["detail"])


class DotacionYAlertasTest(BaseDemo):
    def test_el_encargado_registra_la_dotacion_y_queda_en_la_bitacora(self):
        enc = self.login("encargado", "Encargado.2026!")
        freidora = Estacion.objects.get(nombre="Freidora")
        r = enc.post(f"/api/estaciones/{freidora.id}/dotacion/", {"capacidad_personal": 2}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        freidora.refresh_from_db()
        self.assertEqual(freidora.capacidad_personal, 2)
        ev = BitacoraEvento.objects.get(tipo_evento=TipoEvento.DOTACION)
        self.assertEqual(ev.motivo_correccion, "Dotación de Freidora: 1 → 2")
        for malo in (0, 51, "x", None):
            self.assertEqual(enc.post(f"/api/estaciones/{freidora.id}/dotacion/", {"capacidad_personal": malo},
                                      format="json").status_code, 400)
        pantalla = self.login("pantalla", "Pantalla.2026!")
        self.assertEqual(pantalla.post(f"/api/estaciones/{freidora.id}/dotacion/", {"capacidad_personal": 3},
                                       format="json").status_code, 403)

    def test_alerta_roja_cuando_el_lote_supera_el_25_por_ciento_del_esperado(self):
        t0 = timezone.now().replace(microsecond=0)
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=t0 - timedelta(seconds=300))
        servicios.procesar_pulsacion(PLANCHA, t0 - timedelta(seconds=240))
        # Cocinar carne espera 180 s (punta) o 160 s (valle): 240 s transcurridos superan el 25 % en ambos casos.
        alertas = servicios.alertas(t0)
        self.assertTrue(any(a["tipo"] == "ROJO" and a["tarea"] == "Cocinar carne" for a in alertas))
        c = self.login("encargado", "Encargado.2026!")
        self.assertTrue(any(a["tipo"] == "ROJO" for a in c.get("/api/alertas/").data["alertas"]))
        self.assertEqual(self.login("pantalla", "Pantalla.2026!").get("/api/alertas/").status_code, 403)

    def test_alerta_de_cola_cuando_la_espera_supera_el_umbral_de_la_estacion(self):
        ahora = timezone.now()
        registrar_orden([LineaOrden(self.hamburguesa.id, 1)], hora_llegada=ahora - timedelta(seconds=200))
        # Umbral de Plancha: 120 s; el lote lleva 200 s disponible.
        alertas = servicios.alertas(ahora)
        self.assertTrue(any(a["tipo"] == "COLA" and a["estacion"] == "Plancha" for a in alertas))
