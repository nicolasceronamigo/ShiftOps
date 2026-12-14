"""Carga los datos base de la demo: estaciones, botones, recetas, tiempos esperados, insumos y usuarios.

Uso: python manage.py cargar_demo
Es idempotente: se puede ejecutar varias veces sin duplicar datos.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from cuentas.models import Rol, Usuario
from linea_base.models import Insumo, LineaBaseProyeccion
from operacion.models import Boton, Estacion, TareaEstacion
from recetas.models import DependenciaTareaItem, Franja, Item, Tarea, TareaItem, TiempoEsperado

ESTACIONES = [  # nombre, tecla, umbral de alerta en cola (s)
    ("Freidora", "1", 180), ("Plancha", "2", 120), ("Armado", "3", 120), ("Despacho", "4", 90),
]
TAREAS = [  # nombre, estación, cantidad por lote
    ("Freír papas", "Freidora", 6), ("Cocinar carne", "Plancha", 4),
    ("Armar hamburguesa", "Armado", 4), ("Despachar", "Despacho", 10),
]
RECETAS = {  # ítem: [(tarea, predecesoras, esperado punta, esperado valle)]
    "Hamburguesa": [("Cocinar carne", [], 180, 160), ("Armar hamburguesa", ["Cocinar carne"], 120, 100),
                    ("Despachar", ["Armar hamburguesa"], 60, 50)],
    "Papas fritas": [("Freír papas", [], 240, 210), ("Despachar", ["Freír papas"], 60, 50)],
}
USUARIOS = [  # SOLO PARA DESARROLLO: cambiar las contraseñas antes de cualquier uso real.
    ("admin", "Admin.2026!", Rol.ADMINISTRADOR, True),
    ("encargado", "Encargado.2026!", Rol.ENCARGADO, False),
    ("pantalla", "Pantalla.2026!", Rol.PANTALLA, False),
    ("pos", "Pos.2026!", Rol.POS, False),
]


# Proyección horaria de ejemplo (franja, unidades proyectadas, bolsas entregadas al turno): cubre el horario de
# atención para que las tandas planificadas aparezcan en la cola de Freidora a cualquier hora de la demostración.
PROYECCION = [("12:00-12:59", 230, 12), ("13:00-13:59", 260, 12), ("19:00-19:59", 200, 10)] + [
    (f"{h:02d}:00-{h:02d}:59", u, -(-u * 11 // 250) + 1)  # entregado = bolsas con 10 % de incremento + 1
    for h, u in [(11, 120), (14, 180), (15, 100), (16, 80), (17, 90), (18, 150), (20, 220), (21, 170), (22, 90),
                 (23, 60)]]


class Command(BaseCommand):
    """python manage.py cargar_demo: estaciones, teclas 1–4, recetas con tiempos punta/valle, insumo PAP-01 con
    proyección horaria y usuarios de prueba. Es idempotente: puede ejecutarse varias veces.
    """
    help = "Carga los datos base de la demo de ShiftOps"

    @transaction.atomic
    def handle(self, *args, **opts):
        est = {}
        for nombre, tecla, umbral in ESTACIONES:
            e, _ = Estacion.objects.get_or_create(nombre=nombre, defaults={"umbral_alerta_tiempo": umbral})
            Boton.objects.get_or_create(tecla_asignada=tecla, defaults={"estacion": e})
            est[nombre] = e
        tareas = {}
        for nombre, estacion, lote in TAREAS:
            t, _ = Tarea.objects.get_or_create(nombre=nombre, defaults={"cantidad_lote": lote})
            TareaEstacion.objects.get_or_create(tarea=t, estacion=est[estacion])
            tareas[nombre] = t
        for item_nombre, pasos in RECETAS.items():
            item, _ = Item.objects.get_or_create(nombre=item_nombre)
            ti = {}
            for tarea, _, punta, valle in pasos:
                ti[tarea], _ = TareaItem.objects.get_or_create(item=item, tarea=tareas[tarea])
                TiempoEsperado.objects.get_or_create(tarea_item=ti[tarea], franja_horaria=Franja.PUNTA,
                                                     defaults={"duracion_esperada": punta})
                TiempoEsperado.objects.get_or_create(tarea_item=ti[tarea], franja_horaria=Franja.VALLE,
                                                     defaults={"duracion_esperada": valle})
            for tarea, preds, _, _ in pasos:
                for p in preds:
                    DependenciaTareaItem.objects.get_or_create(tarea_item=ti[tarea], tarea_predecesora=ti[p])
        papas, _ = Insumo.objects.get_or_create(codigo="PAP-01", defaults={
            "nombre": "Papas prefritas", "unidades_por_bolsa": 25, "caducidad_minutos": 7, "bolsas_por_parada": 2})
        if papas.tarea_item_id is None:  # las tandas de este insumo se cocinan en «Freír papas» (cola de Freidora)
            papas.tarea_item = TareaItem.objects.get(item__nombre="Papas fritas", tarea__nombre="Freír papas")
            papas.save(update_fields=["tarea_item"])
        for franja, unidades, entregado in PROYECCION:
            LineaBaseProyeccion.objects.get_or_create(insumo=papas, franja_horaria=franja, defaults={
                "insumo_proyectado": unidades, "inventario_entregado": entregado})
        for nombre, clave, rol, staff in USUARIOS:
            if not Usuario.objects.filter(nombre=nombre).exists():
                Usuario.objects.create_user(nombre, clave, rol=rol, is_staff=staff, is_superuser=staff,
                                            validar_clave=False)  # claves de demostración, solo para desarrollo local
        self.stdout.write(self.style.SUCCESS("Datos de demo cargados"))
