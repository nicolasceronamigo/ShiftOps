"""API de recetas (RF-02, RF-14). Encargado y Administrador editan recetas; los tiempos esperados son de la
Vista 1 (solo Administrador). Las reglas del grafo de la receta se validan con GrafoReceta."""
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from cuentas.permisos import LecturaTodosEscrituraAdmin, LecturaTodosEscrituraSupervision
from operacion.models import TareaEstacion

from .grafo import GrafoReceta
from .models import DependenciaTareaItem, Franja, Item, Tarea, TareaItem, TiempoEsperado


class ItemSerializer(serializers.ModelSerializer):
    """Producto del menú."""
    class Meta:
        model = Item
        fields = "__all__"


class TareaSerializer(serializers.ModelSerializer):
    """Tarea genérica; `cantidad_lote` es el máximo de unidades que la estación procesa a la vez (RF-03)."""
    cantidad_lote = serializers.IntegerField(min_value=1, max_value=1000, required=False)

    class Meta:
        model = Tarea
        fields = "__all__"


class TareaItemSerializer(serializers.ModelSerializer):
    """Paso de una receta. Solo admite tareas y productos activos y tareas con estación asignada."""
    class Meta:
        model = TareaItem
        fields = "__all__"

    def validate(self, data):
        tarea = data.get("tarea") or self.instance.tarea
        item = data.get("item") or self.instance.item
        if not TareaEstacion.objects.filter(tarea=tarea).exists():
            raise serializers.ValidationError("La tarea no tiene estación asignada (Tarea_Estacion)")
        if not tarea.activo or not item.activo:
            raise serializers.ValidationError("La tarea y el producto deben estar activos")
        return data


class DependenciaSerializer(serializers.ModelSerializer):
    """Dependencia entre dos pasos del mismo producto: el paso espera a que termine su predecesor."""
    class Meta:
        model = DependenciaTareaItem
        fields = "__all__"

    def validate(self, data):
        """Reglas de RF-02: ambas tareas del mismo producto, sin autodependencia y sin ciclos.

        En una modificación parcial (PATCH) puede llegar solo uno de los dos campos: el otro se toma del registro
        actual, y la relación anterior se excluye del grafo al buscar ciclos (ya no existirá tras guardar).
        """
        actual = self.instance
        ti = data.get("tarea_item", actual.tarea_item if actual else None)
        pred = data.get("tarea_predecesora", actual.tarea_predecesora if actual else None)
        if ti is None or pred is None:
            raise serializers.ValidationError("Debe indicar la tarea y su predecesora")
        if ti.item_id != pred.item_id:
            raise serializers.ValidationError("Ambas tareas deben pertenecer al mismo ítem")
        if ti.id == pred.id:
            raise serializers.ValidationError("Una tarea no puede depender de sí misma")
        duplicada = DependenciaTareaItem.objects.filter(tarea_item=ti, tarea_predecesora=pred)
        if actual:
            duplicada = duplicada.exclude(pk=actual.pk)
        if duplicada.exists():
            raise serializers.ValidationError("Esa dependencia ya existe")
        if not GrafoReceta(ti.item).validar_ciclos((ti.id, pred.id), excluir=actual.pk if actual else None):
            raise serializers.ValidationError("La dependencia crea un ciclo en la receta")
        return data


class TiempoEsperadoSerializer(serializers.ModelSerializer):
    """Tiempo esperado por paso y franja; la duración debe ser positiva."""
    class Meta:
        model = TiempoEsperado
        fields = "__all__"

    def validate_duracion_esperada(self, valor):
        if valor < 1:
            raise serializers.ValidationError("La duración esperada debe ser mayor que cero")
        return valor


class ItemViewSet(viewsets.ModelViewSet):
    """Productos, con las acciones `receta` (pasos y ruta crítica) y `proceso-esperado` (Vista 1)."""
    queryset = Item.objects.all()
    serializer_class = ItemSerializer
    permission_classes = [LecturaTodosEscrituraSupervision]

    @action(detail=False, url_path="proceso-esperado")
    def proceso_esperado(self, request):
        """Vista 1 (RF-14): tiempo esperado de cada tarea y de cada producto, en punta y valle, con su fuente.

        El tiempo esperado del producto es el de su ruta crítica: las tareas en paralelo no se suman.
        """
        filas = []
        for item in Item.objects.all():
            g = GrafoReceta(item)
            if not g.pasos:
                continue
            totales = {f: (g.ruta_critica(f) or {}).get("total") for f in (Franja.PUNTA, Franja.VALLE)}

            def dato(p, f):
                t = g.tiempos_esperados.get((p.id, f))
                return {"id": t.id, "duracion": t.duracion_esperada, "fuente": t.fuente} if t else None
            filas.append({
                "item": item.id, "nombre": item.nombre, "activo": item.activo,
                "total_punta": totales[Franja.PUNTA], "total_valle": totales[Franja.VALLE],
                "pasos": [{"tarea_item": p.id, "tarea": p.tarea.nombre, "estacion": g.estacion_de[p.id],
                           "predecesoras": g.dependencias.get(p.id, []),
                           "punta": dato(p, Franja.PUNTA), "valle": dato(p, Franja.VALLE)} for p in g.pasos],
            })
        return Response(filas)

    @action(detail=True)
    def receta(self, request, pk=None):
        """Pasos, dependencias y ruta crítica con los tiempos esperados de la franja indicada."""
        item = self.get_object()
        franja = request.query_params.get("franja", Franja.PUNTA)
        g = GrafoReceta(item)
        ruta = g.ruta_critica(franja)
        return Response({
            "item": item.nombre,
            "franja": franja,
            "pasos": [{"tarea_item": p.id, "tarea": p.tarea.nombre, "estacion": g.estacion_de[p.id],
                       "cantidad_lote": p.tarea.cantidad_lote, "predecesoras": g.dependencias.get(p.id, []),
                       "esperado": g.tiempo_esperado(p.id, franja)} for p in g.pasos],
            "ruta_critica": ruta,
        })


class TareaViewSet(viewsets.ModelViewSet):
    queryset = Tarea.objects.all()
    serializer_class = TareaSerializer
    permission_classes = [LecturaTodosEscrituraSupervision]


class TareaItemViewSet(viewsets.ModelViewSet):
    queryset = TareaItem.objects.all()
    serializer_class = TareaItemSerializer
    permission_classes = [LecturaTodosEscrituraSupervision]


class DependenciaViewSet(viewsets.ModelViewSet):
    queryset = DependenciaTareaItem.objects.all()
    serializer_class = DependenciaSerializer
    permission_classes = [LecturaTodosEscrituraSupervision]


class TiempoEsperadoViewSet(viewsets.ModelViewSet):
    queryset = TiempoEsperado.objects.all()
    serializer_class = TiempoEsperadoSerializer
    permission_classes = [LecturaTodosEscrituraAdmin]
