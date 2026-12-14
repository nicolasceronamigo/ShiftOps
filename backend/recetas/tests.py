from django.test import TestCase

# Create your tests here.


class DependenciaPatchTest(TestCase):
    """Revisión de código: modificación parcial (PATCH) de una dependencia sin error 500 ni falsos ciclos."""

    @classmethod
    def setUpTestData(cls):
        import os
        from django.core.management import call_command
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)

    def test_patch_parcial_y_cambio_de_predecesora(self):
        from rest_framework.test import APIClient
        from recetas.models import DependenciaTareaItem, Item, TareaItem
        c = APIClient()
        tok = c.post("/api/auth/login/", {"nombre": "encargado", "password": "Encargado.2026!"}, format="json").data["token"]
        c.credentials(HTTP_AUTHORIZATION="Token " + tok)
        ham = Item.objects.get(nombre="Hamburguesa")
        carne, armar, despachar = (TareaItem.objects.get(item=ham, tarea__nombre=n)
                                   for n in ("Cocinar carne", "Armar hamburguesa", "Despachar"))
        dep = DependenciaTareaItem.objects.get(tarea_item=despachar, tarea_predecesora=armar)
        # Solo se envía un campo: antes provocaba KeyError (500).
        r = c.patch(f"/api/dependencias/{dep.id}/", {"tarea_predecesora": carne.id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        dep.refresh_from_db()
        self.assertEqual(dep.tarea_predecesora_id, carne.id)
        # Volver a la relación original: la anterior se excluye del grafo, no hay falso ciclo.
        self.assertEqual(c.patch(f"/api/dependencias/{dep.id}/", {"tarea_predecesora": armar.id},
                                 format="json").status_code, 200)
        # Un ciclo real sí se rechaza, y también una dependencia repetida.
        dep_armar = DependenciaTareaItem.objects.get(tarea_item=armar)
        r = c.patch(f"/api/dependencias/{dep_armar.id}/", {"tarea_predecesora": despachar.id}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("ciclo", str(r.data))
        r = c.post("/api/dependencias/", {"tarea_item": despachar.id, "tarea_predecesora": armar.id}, format="json")
        self.assertEqual(r.status_code, 400)
