"""Repite CS-05 desde cero con el script corregido: borra el usuario de la app, lo vuelve a crear con
`manage.py sql_usuario_app` y comprueba que la bitacora solo admite SELECT e INSERT.
Ejecutar desde la carpeta backend con el entorno virtual activado:  python cs05_desde_cero.py
"""
import getpass, os, subprocess, sys
import MySQLdb

CLAVE = "ClaveLocal.2026"
USUARIO = "shiftops_app"
HOST_BD, PUERTO, BASE = "127.0.0.1", 3306, "shiftops"

clave_root = os.environ.get("ROOT_PASS")
if clave_root is None:
    clave_root = getpass.getpass("Clave de root de MySQL (no se muestra): ")

print("1) Genero el SQL con manage.py sql_usuario_app")
env = dict(os.environ, PYTHONIOENCODING="utf-8")
r = subprocess.run([sys.executable, "manage.py", "sql_usuario_app", "--clave", CLAVE],
                   capture_output=True, encoding="utf-8", env=env)
if r.returncode != 0:
    print("ERROR al generar el SQL:\n", r.stderr[-1500:]); sys.exit(1)
sentencias = []
for linea in r.stdout.splitlines():
    linea = linea.strip()
    if not linea or linea.startswith("--"):
        continue
    sentencias.append(linea.split(";")[0])
linea_bitacora = [s for s in sentencias if "bitacora_evento" in s.lower()]
print("   Linea de la bitacora:", linea_bitacora[0].split(" TO ")[0] if linea_bitacora else "NO ENCONTRADA")

print("2) Borro el usuario anterior y lo creo de nuevo (sin ningun REVOKE manual)")
root = MySQLdb.connect(host=HOST_BD, port=PUERTO, user="root", passwd=clave_root, charset="utf8mb4")
cur = root.cursor()
cur.execute(f"DROP USER IF EXISTS '{USUARIO}'@'localhost'")
for s in sentencias:
    cur.execute(s)
cur.execute("FLUSH PRIVILEGES")
cur.execute(f"SHOW GRANTS FOR '{USUARIO}'@'localhost'")
print("3) Permisos sobre la bitacora:")
for (g,) in cur.fetchall():
    if "bitacora_evento" in g.lower():
        print("  ", g.split(" TO ")[0])
cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND LOWER(table_name)='bitacora_evento'", (BASE,))
tabla = cur.fetchone()[0]
root.close()

print("4) CS-05: intento UPDATE y DELETE como", USUARIO)
app = MySQLdb.connect(host=HOST_BD, port=PUERTO, user=USUARIO, passwd=CLAVE, db=BASE, charset="utf8mb4")
c = app.cursor()
c.execute(f"SELECT COUNT(*) FROM `{tabla}`")
print("   SELECT permitido, filas en la bitacora:", c.fetchone()[0])
resultados = []
for sql in (f"UPDATE `{tabla}` SET id = id", f"DELETE FROM `{tabla}` LIMIT 1"):
    try:
        c.execute(sql); app.rollback()
        print("   PERMITIDO (MAL):", sql); resultados.append(False)
    except MySQLdb.Error as e:
        print("   RECHAZADO:", e); resultados.append(True)
app.close()
print("\nCS-05:", "APROBADO" if all(resultados) else "FALLO")
