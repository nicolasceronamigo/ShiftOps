@echo off
REM Respaldo de la base de ShiftOps con mysqldump (Windows). Programar con el Programador de tareas.
REM La contraseña se solicita al ejecutar (o use un archivo de opciones con --defaults-extra-file).
setlocal
if "%DB_NAME%"=="" set DB_NAME=shiftops
if "%DB_USER%"=="" set DB_USER=shiftops
if "%DESTINO%"=="" set DESTINO=%USERPROFILE%\respaldos_shiftops
if not exist "%DESTINO%" mkdir "%DESTINO%"
for /f "tokens=2 delims==" %%a in ('wmic os get localdatetime /value') do set FECHA=%%a
set ARCHIVO=%DESTINO%\shiftops_%FECHA:~0,8%_%FECHA:~8,6%.sql
mysqldump --single-transaction --routines --no-tablespaces -u %DB_USER% -p %DB_NAME% > "%ARCHIVO%"
echo Respaldo creado: %ARCHIVO%
endlocal
