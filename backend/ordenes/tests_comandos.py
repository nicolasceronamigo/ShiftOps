import os
from django.core.management import call_command
from django.test import TestCase

from ordenes.models import Orden, OrigenOrden


class ComandosTest(TestCase):
    def test_simular_ordenes_y_procesar_mermas_funcionan(self):
        with open(os.devnull, "w") as salida:
            call_command("cargar_demo", stdout=salida)
            call_command("simular_ordenes", cantidad=3, stdout=salida)
            call_command("procesar_mermas", stdout=salida)
        self.assertEqual(Orden.objects.exclude(origen=OrigenOrden.TANDA).count(), 3)
