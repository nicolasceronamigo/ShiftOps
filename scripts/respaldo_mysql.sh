#!/usr/bin/env bash
# Respaldo diario de la base de ShiftOps con mysqldump (Informe de Diagnóstico §4.4; Informe 2, Tabla 10).
# Programar con cron:  30 3 * * *  /ruta/scripts/respaldo_mysql.sh
# Variables: DB_NAME, DB_USER, DB_HOST (por defecto shiftops / shiftops / 127.0.0.1) y DESTINO (carpeta de respaldos).
# La contraseña se toma de ~/.my.cnf o de la variable MYSQL_PWD; nunca se escribe en este archivo.
set -euo pipefail
DB_NAME="${DB_NAME:-shiftops}"
DB_USER="${DB_USER:-shiftops}"
DB_HOST="${DB_HOST:-127.0.0.1}"
DESTINO="${DESTINO:-$HOME/respaldos_shiftops}"
DIAS="${DIAS_CONSERVACION:-30}"
mkdir -p "$DESTINO"
ARCHIVO="$DESTINO/shiftops_$(date +%Y%m%d_%H%M%S).sql.gz"
mysqldump --single-transaction --routines --no-tablespaces -h "$DB_HOST" -u "$DB_USER" "$DB_NAME" | gzip > "$ARCHIVO"
find "$DESTINO" -name 'shiftops_*.sql.gz' -mtime +"$DIAS" -delete
echo "Respaldo creado: $ARCHIVO"
