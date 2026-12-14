"""Comando para pasar a merma lo vencido del holding; puede programarse con cron."""
from django.core.management.base import BaseCommand

from holding.servicios import procesar_mermas


class Command(BaseCommand):
    """python manage.py procesar_mermas"""
    help = "Registra como merma los ítems del holding vencidos"

    def handle(self, *args, **opts):
        self.stdout.write(f"Unidades registradas como merma: {procesar_mermas()}")
