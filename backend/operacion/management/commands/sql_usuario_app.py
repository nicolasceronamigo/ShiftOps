"""Genera el SQL del usuario de MySQL con mínimo privilegio para la aplicación (Informe 2, Tabla 10; prueba CS-05).

La aplicación usa este usuario para operar: puede leer y escribir todas las tablas, pero en Bitacora_Evento solo
puede consultar e insertar (bitácora de solo inserción). Las migraciones se ejecutan con otro usuario administrador.

Uso:
  python manage.py sql_usuario_app --clave "ClaveSegura.2026" > usuario_app.sql
  mysql -u root -p < usuario_app.sql
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    """python manage.py sql_usuario_app --clave ..."""
    help = "Imprime el SQL que crea el usuario de MySQL de la aplicación con mínimo privilegio"

    def add_arguments(self, parser):
        parser.add_argument("--usuario", default="shiftops_app")
        parser.add_argument("--clave", required=True)
        parser.add_argument("--host", default="localhost")

    def handle(self, *args, usuario, clave, host, **opts):
        base = connection.settings_dict["NAME"]
        cuenta = f"'{usuario}'@'{host}'"
        clave_sql = clave.replace("\\", "\\\\").replace("'", "''")
        lineas = [f"-- Usuario de la aplicación ShiftOps con mínimo privilegio (base `{base}`)",
                  f"CREATE USER IF NOT EXISTS {cuenta} IDENTIFIED BY '{clave_sql}';"]
        bitacora_encontrada = False
        for tabla in sorted(connection.introspection.table_names()):
            # Se compara sin distinguir mayúsculas: en Windows MySQL guarda los nombres en minúsculas
            # (lower_case_table_names=1) y con una comparación exacta la bitácora quedaría con UPDATE y DELETE.
            if tabla.lower() == "bitacora_evento":
                bitacora_encontrada = True
                lineas.append(f"GRANT SELECT, INSERT ON `{base}`.`{tabla}` TO {cuenta};  -- solo inserción")
            else:
                lineas.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{base}`.`{tabla}` TO {cuenta};")
        if not bitacora_encontrada:
            raise CommandError("No se encontró la tabla de la bitácora; ejecute antes 'python manage.py migrate'.")
        lineas.append("FLUSH PRIVILEGES;")
        self.stdout.write("\n".join(lineas))
