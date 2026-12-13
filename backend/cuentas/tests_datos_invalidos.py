"""Envía datos inválidos a los endpoints de escritura y comprueba que se rechacen con 400 (nunca 500)
y que no queden registros creados. Cubre campos obligatorios, rangos, tiempos, unicidad y formato."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from cuentas.models import Rol, Usuario
from holding.models import ItemAlmacenado
from linea_base.models import Insumo, LineaBaseProyeccion
from operacion.models import Boton, Estacion
from ordenes.models import Orden
from recetas.models import Item, Tarea, TareaItem, TiempoEsperado


class DatosInvalidosTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user("admin_t", "Cocina.Segura.2026", rol=Rol.ADMINISTRADOR,
                                                is_staff=True, is_superuser=True)
        cls.pos = Usuario.objects.create_user("pos_t", "Cocina.Segura.2026", rol=Rol.POS)
        cls.item = Item.objects.create(nombre="Hamburguesa")
        cls.tarea = Tarea.objects.create(nombre="Armar", cantidad_lote=1)
        cls.paso = TareaItem.objects.create(tarea=cls.tarea, item=cls.item)
        cls.est = Estacion.objects.create(nombre="Plancha")
        cls.ins = Insumo.objects.create(codigo="PAN", nombre="Pan", unidades_por_bolsa=10,
                                        caducidad_minutos=60, bolsas_por_parada=1)
        cls.proy = LineaBaseProyeccion.objects.create(insumo=cls.ins, franja_horaria="12:00-12:59",
                                                      insumo_proyectado=50)

    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def rechaza(self, url, datos, etiqueta="", metodo="post"):
        r = getattr(self.c, metodo)(url, datos, format="json")
        self.assertEqual(r.status_code, 400, f"{etiqueta or datos} -> {r.status_code} {getattr(r, 'data', '')}")

    # ---- insumos
    def test_insumos_invalidos(self):
        base = {"codigo": "ARO", "nombre": "Aros", "unidades_por_bolsa": 10, "caducidad_minutos": 30,
                "bolsas_por_parada": 1}
        casos = [({}, "vacío"), ({**base, "codigo": ""}, "codigo vacío"), ({**base, "codigo": "A B"}, "espacio"),
                 ({**base, "codigo": "A" * 21}, "codigo largo"), ({**base, "codigo": "PAN"}, "duplicado"),
                 ({**base, "nombre": ""}, "nombre vacío"), ({**base, "nombre": "x" * 81}, "nombre largo"),
                 ({**base, "unidades_por_bolsa": 0}, "unidades 0"), ({**base, "unidades_por_bolsa": -1}, "unidades -1"),
                 ({**base, "unidades_por_bolsa": 100001}, "unidades max"), ({**base, "unidades_por_bolsa": "abc"}, "texto"),
                 ({**base, "caducidad_minutos": 0}, "caducidad 0"), ({**base, "bolsas_por_parada": 0}, "bolsas 0"),
                 ({**base, "bolsas_por_parada": 1001}, "bolsas max")]
        for datos, e in casos:
            self.rechaza("/api/insumos/", datos, e)
        self.assertEqual(Insumo.objects.count(), 1)

    def test_proyecciones_invalidas(self):
        base = {"insumo": self.ins.id, "franja_horaria": "13:00-13:59", "insumo_proyectado": 10}
        for datos, e in [({}, "vacío"), ({**base, "franja_horaria": "25:00-25:59"}, "franja 25"),
                         ({**base, "franja_horaria": ""}, "franja vacía"), ({**base, "franja_horaria": "abc"}, "franja texto"),
                         ({**base, "insumo_proyectado": -5}, "proyectado negativo"),
                         ({**base, "insumo_proyectado": "x"}, "proyectado texto"),
                         ({**base, "insumo": 9999}, "insumo inexistente")]:
            self.rechaza("/api/proyecciones/", datos, e)
        for v in (-1, "abc", 100001, None, ""):
            self.rechaza(f"/api/proyecciones/{self.proy.id}/inventario/", {"inventario_entregado": v}, f"inventario {v}")
        self.assertEqual(LineaBaseProyeccion.objects.count(), 1)

    # ---- operación
    def test_estaciones_invalidas(self):
        for datos, e in [({}, "vacío"), ({"nombre": ""}, "nombre vacío"), ({"nombre": "Plancha"}, "duplicada"),
                         ({"nombre": "x" * 61}, "nombre largo"),
                         ({"nombre": "E1", "capacidad_personal": 0}, "capacidad 0"),
                         ({"nombre": "E1", "capacidad_personal": 51}, "capacidad 51"),
                         ({"nombre": "E1", "capacidad_personal": -2}, "capacidad -2"),
                         ({"nombre": "E1", "capacidad_personal": "x"}, "capacidad texto"),
                         ({"nombre": "E1", "umbral_alerta_tiempo": 0}, "umbral 0"),
                         ({"nombre": "E1", "umbral_alerta_tiempo": 36001}, "umbral max")]:
            self.rechaza("/api/estaciones/", datos, e)
        self.assertEqual(Estacion.objects.count(), 1)

    def test_botones_invalidos(self):
        Boton.objects.create(tecla_asignada="1", estacion=self.est)
        for datos, e in [({}, "vacío"), ({"tecla_asignada": "", "estacion": self.est.id}, "tecla vacía"),
                         ({"tecla_asignada": "7", "estacion": self.est.id}, "tecla 7"),
                         ({"tecla_asignada": "0", "estacion": self.est.id}, "tecla 0"),
                         ({"tecla_asignada": "a", "estacion": self.est.id}, "tecla letra"),
                         ({"tecla_asignada": "1", "estacion": self.est.id}, "tecla repetida"),
                         ({"tecla_asignada": "2", "estacion": 9999}, "estación inexistente"),
                         ({"tecla_asignada": "2"}, "sin estación")]:
            self.rechaza("/api/botones/", datos, e)
        self.assertEqual(Boton.objects.count(), 1)

    # ---- holding
    def test_holding_invalido(self):
        ahora = timezone.now()
        base = {"item": self.item.id, "cantidad_disponible": 5,
                "hora_almacenado": ahora.isoformat(), "hora_merma": (ahora + timedelta(minutes=7)).isoformat()}
        for datos, e in [({}, "vacío"), ({**base, "hora_merma": (ahora - timedelta(minutes=1)).isoformat()}, "merma antes"),
                         ({**base, "hora_merma": base["hora_almacenado"]}, "merma igual"),
                         ({**base, "cantidad_disponible": -1}, "cantidad negativa"),
                         ({**base, "cantidad_disponible": "x"}, "cantidad texto"),
                         ({**base, "item": 9999}, "item inexistente"), ({**base, "hora_merma": "no-fecha"}, "fecha mala"),
                         ({k: v for k, v in base.items() if k != "item"}, "sin item")]:
            self.rechaza("/api/holding/", datos, e)
        self.assertEqual(ItemAlmacenado.objects.count(), 0)

    # ---- órdenes
    def test_ordenes_invalidas(self):
        it = self.item.id
        casos = [({}, "vacío"), ({"items": []}, "sin productos"), ({"items": "x"}, "items texto"),
                 ({"items": [{"item": it, "cantidad": 0}]}, "cantidad 0"),
                 ({"items": [{"item": it, "cantidad": -1}]}, "cantidad -1"),
                 ({"items": [{"item": it, "cantidad": 101}]}, "cantidad 101"),
                 ({"items": [{"item": it, "cantidad": "x"}]}, "cantidad texto"),
                 ({"items": [{"item": 0, "cantidad": 1}]}, "item 0"), ({"items": [{"cantidad": 1}]}, "sin item"),
                 ({"items": [{"item": it}]}, "sin cantidad"),
                 ({"items": [{"item": it, "cantidad": 1, "detalle": "x" * 201}]}, "detalle largo"),
                 ({"items": [{"item": 99999, "cantidad": 1}]}, "item inexistente")]
        for datos, e in casos:
            self.rechaza("/api/ordenes/", datos, e)
        self.assertEqual(Orden.objects.count(), 0)

    # ---- recetas
    def test_recetas_invalidas(self):
        for datos, e in [({}, "vacío"), ({"nombre": ""}, "nombre vacío"), ({"nombre": "Hamburguesa"}, "duplicado"),
                         ({"nombre": "x" * 81}, "nombre largo")]:
            self.rechaza("/api/items/", datos, e)
        for datos, e in [({}, "vacío"), ({"nombre": ""}, "vacío"), ({"nombre": "Armar"}, "duplicada"),
                         ({"nombre": "T2", "cantidad_lote": 0}, "lote 0"), ({"nombre": "T2", "cantidad_lote": -1}, "lote -1"),
                         ({"nombre": "T2", "cantidad_lote": "x"}, "lote texto")]:
            self.rechaza("/api/tareas/", datos, e)
        base = {"tarea_item": self.paso.id, "franja_horaria": "ALMUERZO", "duracion_esperada": 30}
        for datos, e in [({}, "vacío"), ({**base, "duracion_esperada": 0}, "duración 0"),
                         ({**base, "duracion_esperada": -5}, "duración negativa"),
                         ({**base, "duracion_esperada": "x"}, "duración texto"),
                         ({**base, "franja_horaria": "INVENTADA"}, "franja inventada"),
                         ({**base, "tarea_item": 9999}, "paso inexistente")]:
            self.rechaza("/api/tiempos-esperados/", datos, e)
        self.rechaza("/api/dependencias/", {"tarea_item": self.paso.id, "tarea_predecesora": self.paso.id}, "autodependencia")
        self.rechaza("/api/dependencias/", {}, "dependencia vacía")
        self.assertEqual(TiempoEsperado.objects.count(), 0)
