# ShiftOps · Posta Digital (PMV)

Código base del módulo **Posta Digital** de ShiftOps, construido según el Informe Etapa II:

- **Backend:** Python 3.12 (compatible con 3.10 a 3.14) · Django 5.2 LTS · Django REST Framework · django-rest-knox (tokens guardados como hash)
- **Base de datos:** MySQL 8.0 (motor oficial del proyecto; las pruebas se ejecutan sobre MySQL 8.0.46), con las **18 tablas del modelo de datos** del equipo
- **Frontend:** Angular 18 (componentes standalone) · Bootstrap 5
- **Importación Excel:** openpyxl (la proyección por franja se carga desde CSV o .xlsx)

## Estructura

```
backend/
  config/        configuración de Django (settings, urls)
  cuentas/       Usuario, roles, login con token (RF-13)
  recetas/       Item, Tarea, Tarea_Item, Dependencia_Tarea_Item, Tiempo_Esperado (RF-02, RF-14)
  recetas/grafo.py          GrafoReceta: ciclos, orden de ejecución y ruta crítica esperada
  operacion/     Estacion, Boton, Tarea_Estacion, Actividad_Tarea; cola y botón (RF-03 a RF-06)
  operacion/dispositivos.py DispositivoEntrada (abstracta), TecladoSimulado, BotonInalambrico
  ordenes/       Orden, Detalle_Item_Orden; recepción y desglose en lotes (RF-01)
  ordenes/fuentes.py        FuenteOrdenes (abstracta), OrdenesSimuladas, IntegracionPOS
  holding/       Item_Almacenado, Merma (RF-04, RF-18)
  linea_base/    Insumo, Linea_Base_Proyeccion; importación, bolsas y tandas (RF-16, RF-17)
  linea_base/tandas.py      Tanda (calculada, no se almacena): tiempo por porción
  analisis/      Resumen_Estadistico y cálculos con pruebas unitarias (RF-07 a RF-12, RF-15, RNF-08)
  analisis/analizador.py    AnalizadorProceso: punto de entrada del análisis
  bitacora/      Bitacora_Evento, de solo inserción, con el usuario de cada corrección (RF-06, RNF-05)
scripts/         respaldo diario con mysqldump (Linux y Windows) y cs05_desde_cero.py (prueba CS-05)
pruebas_e2e/     prueba de integración de punta a punta con navegador (Playwright)
frontend/
  src/app/core/  sesión, token, guard por rol, servicio de la API
  src/app/components/ navbar (menú por rol, se pliega en pantallas angostas)
  src/app/pages/ login, estación, panel del encargado, recetas, Vista 1, Vista 2, estaciones y botones (cada una con .ts, .html y .css)
```

## 1. Base de datos (MySQL)

```sql
CREATE DATABASE shiftops CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'shiftops'@'localhost' IDENTIFIED BY 'shiftops_dev';
GRANT ALL PRIVILEGES ON shiftops.* TO 'shiftops'@'localhost';
GRANT ALL PRIVILEGES ON test_shiftops.* TO 'shiftops'@'localhost';  -- para las pruebas
FLUSH PRIVILEGES;
```

Los datos de conexión se pueden cambiar con variables de entorno: `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`.

## 2. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    ·    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py cargar_demo          # estaciones, botones 1–4, recetas, tiempos, insumo y usuarios de prueba
python manage.py test                 # 167 pruebas, incluidas PF-01 (CP-01 a CP-05), PS-01 (CS-01 a CS-04) y las validaciones de entrada
python manage.py runserver            # API en http://localhost:8000/api/
```

> En Windows, `mysqlclient` se instala con la rueda precompilada de pip. En Linux se necesitan antes
> los paquetes `default-libmysqlclient-dev`, `pkg-config` y `build-essential`.
>
> **Motor:** use MySQL 8.0. El panel de XAMPP dice «MySQL» pero instala MariaDB 10.4, que Django 5.2 no acepta
> (error en `migrate`). Instale MySQL Community Server 8.0.

**Configuración de producción:** copie `backend/.env.example` como `backend/.env` y defina `DJANGO_DEBUG=0`,
`DJANGO_SECRET_KEY` y `DB_PASSWORD` (con DEBUG apagado el sistema no arranca sin ellas) y los datos del usuario de MySQL de la aplicación. `.env` no se sube a GitHub.

**Usuario de MySQL con mínimo privilegio (prueba CS-05):** las migraciones se ejecutan con el usuario administrador;
la aplicación opera con un usuario que no puede modificar ni borrar la bitácora:

```bash
python manage.py sql_usuario_app --clave "UnaClaveSegura" > usuario_app.sql
mysql -u root -p < usuario_app.sql      # crea shiftops_app: SELECT/INSERT en Bitacora_Evento; lectura y escritura en el resto
```

Prueba CS-05 completa (genera el SQL, recrea `shiftops_app`, y comprueba que UPDATE y DELETE sobre la bitácora se rechazan; pide la clave de root sin mostrarla):

```bash
cd backend
python ../scripts/cs05_desde_cero.py
```

**Validación de contraseñas:** al crear usuarios con `create_user`, `createsuperuser` o el alta de `/admin`, se exigen los
validadores de Django (largo mínimo, no común, no solo numérica, no parecida al nombre). Solo `cargar_demo` los omite, porque
crea cuentas de demostración. El inicio de sesión rechaza usuario de más de 60 caracteres y contraseña de más de 128.

**Respaldo diario:** `scripts/respaldo_mysql.sh` (Linux, con cron) o `scripts/respaldo_mysql.bat` (Windows, con el
Programador de tareas) generan un `mysqldump` con fecha y conservan 30 días.

Generar órdenes simuladas (en la implementación real llegan desde el POS):

```bash
python manage.py simular_ordenes --cantidad 5             # 5 órdenes de inmediato
python manage.py simular_ordenes --cada 20 --cantidad 30  # una orden cada 20 s
python manage.py procesar_mermas                          # pasa a merma lo vencido del holding
```

## 3. Frontend

```bash
cd frontend
npm install
npx ng serve        # http://localhost:4200
```

La URL de la API está en `src/app/core/api.config.ts`.

## Usuarios de prueba (solo desarrollo)

| Usuario | Contraseña | Rol | Entra a |
|---|---|---|---|
| admin | Admin.2026! | Administrador | Panel y `/admin` de Django |
| encargado | Encargado.2026! | Encargado | Panel del encargado |
| pantalla | Pantalla.2026! | Pantalla de estación | Pantalla de estación |
| pos | Pos.2026! | Cuenta de servicio del POS | Solo `POST /api/ordenes/` |

**Cambiar estas contraseñas antes de cualquier uso fuera del computador de desarrollo.**

## Cómo probar el flujo

1. Entrar a http://localhost:4200 con `pantalla` (pantalla de estación).
2. Ejecutar `python manage.py simular_ordenes --cantidad 3`.
3. Presionar las teclas **1–4** (o **F1–F4**): Freidora, Plancha, Armado y Despacho.
   La 1.ª pulsación inicia el primer lote de la cola de esa estación y la 2.ª lo termina; al terminar,
   las tareas que dependían de él pasan a la cola de la estación siguiente. Con la cola vacía, la tecla de la
   Freidora inicia la siguiente **tanda planificada** y, al terminarla, las porciones pasan al **holding** (con su hora límite),
   visible en Despacho.
4. En otra ventana, entrar con `encargado` o `admin` y recorrer el menú:
   - **Panel del encargado:** indicadores del turno, alertas, dotación por estación, recomendación de refuerzo con sus datos
     de respaldo, holding y mermas, inventario entregado al turno, órdenes (con «lista para entrega»), marcas por revisar
     (con botón para corregir) y correcciones con su usuario.
   - **Recetas:** productos, tareas, estación de cada tarea, cantidad por lote y dependencias.
   - **Vista 1 · Proceso esperado (admin):** tiempos esperados con su fuente, insumos, importación CSV/Excel de la proyección,
     bolsas y tandas, e inventario entregado.
   - **Vista 2 · Real y comparación (admin y encargado):** estadísticas, acumulación en cola, ruta crítica real vs. esperada,
     y comparación con semáforo (tiempos, tandas, inventario/saldo/merma). Todo exportable a CSV.
   - **Estaciones y botones (admin):** estaciones, teclas 1–6, rangos del semáforo, umbral de utilización e incremento.
5. Para ver reportes con datos, deje correr la simulación y use la fecha de hoy en la Vista 2.

**Prueba de integración (navegador + API + base de datos):** con el backend (base recién cargada con `cargar_demo`)
y el frontend levantados, entre las 11:00 y las 23:59:

```bash
pip install -r pruebas_e2e/requirements.txt
python -m playwright install chromium
python pruebas_e2e/prueba_e2e.py         # 21 verificaciones del flujo de la demo
```

## Requisitos funcionales: dónde están

| Requisito | Backend | Pantalla |
|---|---|---|
| RF-01 Recepción de órdenes | `ordenes/fuentes.py` (`OrdenesSimuladas`, `IntegracionPOS`), `ordenes/servicios.py` | Panel |
| RF-02 Recetas y dependencias | `recetas/views.py` (rechaza ciclos y tareas sin estación) | Recetas |
| RF-03 Cola por estación y lotes | `operacion/servicios.py` (`cola`), `ordenes/servicios.py` (`_partir`: lotes de hasta `Cantidad_lote`) | Estación |
| RF-04 Pulsación del botón | `operacion/dispositivos.py` (`TecladoSimulado`, `BotonInalambrico`), `operacion/servicios.py` | Estación |
| RF-05 Orden lista para entrega | `ordenes/views.py` (`lista_para_entrega`) | Panel |
| RF-06 Corrección de marcas | `operacion/servicios.py` (`corregir_marca`, `marcas_por_revisar`); bitácora con usuario | Panel |
| RF-07 Tres tiempos de la orden | `ordenes/views.py` | Panel y Vista 2 |
| RF-08 Acumulación en cola | `analisis/servicios.py` (`acumulacion`) | Vista 2 |
| RF-09 Ruta crítica real y esperada | `analisis/servicios.py` (`ruta_critica_orden`) | Vista 2 |
| RF-10 Utilización y recomendación | `analisis/servicios.py` (`recomendaciones`, `comparar_dotacion`) | Panel |
| RF-11 Semáforo y alertas | `operacion/servicios.py` (`estado_semaforo`, `alertas`) | Estación y Panel |
| RF-12 Estadísticas y CSV | `analisis/servicios.py` (`estadisticas_agrupadas`, `a_csv`) | Vista 2 |
| RF-13 Roles | `cuentas/permisos.py` | Menú por rol |
| RF-14 Tiempos esperados con fuente | `recetas/views.py` (`proceso_esperado`) | Vista 1 |
| RF-15 Comparación real vs. esperado | `analisis/servicios.py` (`comparacion`) | Vista 2 |
| RF-16 Importar proyección | `linea_base/servicios.py` (`importar_proyeccion`) | Vista 1 |
| RF-17 Bolsas, tandas y tiempo por porción | `linea_base/views.py` (`BolsasTandasView`), `linea_base/tandas.py` (`Tanda`) | Vista 1, Vista 2 y Estación |
| RF-18 Inventario entregado, saldo y merma | `linea_base/views.py`, `analisis/servicios.py` | Vista 1, Panel (registro) y Vista 2 |
| RNF-09 Estaciones, botones y parámetros sin tocar código | `operacion/views.py` (teclas 1–6), `config/ajustes.py` | Estaciones y botones |

## API principal

| Método y ruta | Rol | Descripción |
|---|---|---|
| `POST /api/auth/login/` | — | `{nombre, password}` → `{token, rol}` (limitado por dirección: 20/min; la sesión vence tras 8 h sin uso) |
| `GET /api/tablero/` | Pantalla, Encargado, Admin | Estaciones: lote en curso, cola, tandas planificadas, bloqueados, semáforo y holding vigente |
| `POST /api/pulsaciones/` | Pantalla, Encargado, Admin | `{tecla}` (1–6 o F1–F6) → inicia o termina según el estado |
| `POST /api/ordenes/` | POS, Admin | `{items: [{item, cantidad}]}` → registra y desglosa en lotes |
| `GET /api/ordenes/?fecha=&origen=` | Encargado, Admin | Órdenes con lotes, estado de entrega y los tres tiempos (sin fecha: las 50 más recientes; con fecha: todas las del día) |
| `GET /api/ordenes/{id}/ruta-critica/` | Encargado, Admin | Ruta crítica real y esperada de la orden |
| `POST /api/actividades/{id}/corregir/` | Encargado, Admin | `{campo, nueva_hora, motivo}`; hora vacía = anular inicio / reabrir término |
| `GET /api/alertas/` | Encargado, Admin | Lotes en rojo y esperas sobre el umbral |
| `GET /api/marcas-revisar/` | Encargado, Admin | Marcas sospechosas del día: lote abierto más de 3 veces lo esperado o pulsación doble (< 5 s) |
| `GET /api/reportes/indicadores/?fecha=&origen=` | Encargado, Admin | Órdenes, tiempos promedio frente a lo esperado, alertas y merma (Panel y Vista 2) |
| `POST /api/estaciones/{id}/dotacion/` | Encargado, Admin | `{capacidad_personal}` (queda en la bitácora) |
| `GET /api/items/{id}/receta/?franja=PUNTA` | Todos | Pasos, dependencias y ruta crítica |
| `GET /api/items/proceso-esperado/` | Encargado, Admin | Vista 1: tiempos por franja con su fuente y total del producto |
| `GET /api/linea-base/bolsas-tandas/?incremento=0.10` | Encargado, Admin | Bolsas y tandas por insumo y franja |
| `POST /api/linea-base/importar/` | Admin | Multipart `archivo` (CSV o .xlsx, máx. 2 MB): informe de filas cargadas y rechazadas |
| `POST /api/proyecciones/{id}/inventario/` | Encargado, Admin | `{inventario_entregado}` |
| `GET /api/reportes/estadisticas/?medida=&por=&fecha=&formato=csv` | Encargado, Admin | Promedio, mediana, desviación, P90, mín. y máx. |
| `GET /api/reportes/acumulacion/?fecha=` | Encargado, Admin | Máximo de lotes en cola por franja de 15 min |
| `GET /api/reportes/recomendaciones/?fecha=` | Encargado, Admin | Utilización, recomendaciones y antes/después de la dotación |
| `GET /api/reportes/comparacion/?fecha=&formato=csv&seccion=` | Encargado, Admin | Real vs. esperado con semáforo (tiempos, tandas, inventario) |
| `GET/PUT /api/configuracion/` | Lectura: Encargado, Admin · Escritura: Admin | Rangos del semáforo, umbral de utilización e incremento |
| `POST /api/holding-procesar-mermas/` | Encargado, Admin | Pasa a merma lo vencido |
| `GET /api/bitacora/?tipo=CORRECCION,DOTACION` | Encargado, Admin | Eventos (solo lectura), con el usuario de cada corrección |
| CRUD `/api/estaciones/`, `/api/botones/`, `/api/insumos/`, `/api/proyecciones/`, `/api/tiempos-esperados/` | Admin (escritura) | Catálogos |
| CRUD `/api/items/`, `/api/tareas/`, `/api/tareas-items/`, `/api/tareas-estaciones/`, `/api/dependencias/` | Encargado y Admin (escritura) | Recetas |

Todos los reportes (`GET /api/reportes/...`) aceptan `?origen=POS` o `?origen=SIMULADA` para separar las órdenes reales del POS de las simuladas de la demo; sin el parámetro incluyen ambas. Las tandas internas nunca cuentan como órdenes de clientes. El filtro alcanza también a la recomendación de refuerzo y al resumen estadístico guardado (`POST /api/analisis/generar-resumen/` con `{origen}`); como `Resumen_Estadistico` no tiene columna de origen, el resumen guardado corresponde al origen elegido la última vez que se generó.

Los reportes y el CSV no incluyen datos de trabajadores (RNF-06). El CSV neutraliza celdas que empiezan con `=`, `+`, `-` o `@`.

## Decisiones de implementación sobre el modelo de datos

- **Usuario:** además de `nombre` y `rol`, Django agrega `password` (hash PBKDF2) y `last_login`, necesarias para
  iniciar sesión de forma segura.
- **Estado del lote:** no se guarda; se deduce de las horas de `Actividad_Tarea`
  (sin `Hora_inicio_espera` = esperando tareas previas; con ella = en cola; con `Hora_Inicio` = en curso; con `Hora_Fin` = terminado).
- **`Orden.Hora_inicio_cola`:** se registra cuando comienza la primera tarea de la orden;
  **`Hora_entrega`:** cuando termina la última.
- **Despacho:** es el último paso de la receta de cada ítem, por lo que se crea un lote de despacho por ítem de la orden.
- **Lotes:** una orden de más unidades que `Tarea.Cantidad_lote` se divide en lotes de hasta ese tamaño (p. ej. 6 con tope 4 = 4 + 2).
  **Liberación por etapa completa:** una tarea posterior queda disponible cuando terminan *todos* los lotes de las tareas
  de las que depende (no se arma la mitad de una orden mientras la otra mitad se cocina).
- **Estación de una tarea:** si una tarea tiene varias estaciones asignadas, sus lotes van a la primera asignada
  (estación principal); las demás son alternativas registradas, no estaciones simultáneas.
- **Pasos finales:** los pasos sin sucesores (en la demo, Despachar) se hacen para la cantidad total del producto,
  incluidas las unidades tomadas del holding; los anteriores, solo para las unidades que hay que producir.
- **Concurrencia:** cada pulsación bloquea la fila de su estación (`select_for_update`) dentro de una transacción, así
  que dos pulsaciones simultáneas en la misma estación nunca inician dos lotes; la pantalla bloquea el reenvío por
  estación mientras espera la respuesta, sin impedir que otras estaciones registren sus pulsaciones.
- **Holding:** al llegar una orden se usan primero los ítems listos no vencidos; solo se producen las unidades que faltan,
  y el paso final (Despacho) se hace para toda la cantidad. El holding se **llena automáticamente** al terminar una tanda
  (porciones = unidades por bolsa × bolsas por parada) y tiene como hora límite la caducidad del insumo.
- **Tandas iniciadas y producidas:** una tanda en curso ya ocupa su lugar en el plan (el botón no la inicia dos veces),
  pero solo cuenta como **producida** cuando termina; una tanda reabierta por corrección deja de contar como producida.
- **Tandas:** cuando la cola de la Freidora está vacía, su botón inicia la siguiente tanda planificada de la franja
  (bolsas = ⌈unidades × (1 + incremento) ÷ unidades por bolsa⌉; tandas = ⌈bolsas ÷ bolsas por parada⌉). Internamente se
  guarda como una orden con `Origen = TANDA`, que no aparece como orden de cliente ni cuenta en las estadísticas de órdenes.
- **Columnas sobre el modelo de 18 tablas** (no se agregan tablas): `Insumo.Unidad_inventario`, `Insumo.Tarea_Item_Id`
  (tarea que produce el insumo), `Tiempo_Esperado.Fuente` (levantamiento / ficha técnica / estimación), `Orden.Origen`
  (simulada / POS / tanda), `Merma.Hora_registro` y `Bitacora_Evento.Usuario_Id` (quién hizo una corrección o un cambio de
  dotación; vacío en las pulsaciones del botón, que no identifican personas). Además de las 18 tablas, Django crea sus
  tablas técnicas (migraciones, tokens de sesión, permisos).
- **Parámetros modificables (RNF-09):** se guardan en `ajustes_shiftops.json` (o la ruta de la variable `SHIFTOPS_AJUSTES`);
  no se versiona. Si falta o está dañado se usan los valores por defecto (verde ≤ 10 %, amarillo ≤ 25 %, utilización 85 %, incremento 10 %).
- **Correcciones:** cada corrección es un evento nuevo con `Usuario_Id`, motivo y la marca original (hora anterior y nueva)
  en `motivo_correccion`. No se aceptan horas futuras ni reabrir un lote cuya tarea siguiente ya comenzó.
- **Sesión:** el token (django-rest-knox, guardado como hash) vence tras 8 horas sin uso y cada solicitud lo renueva;
  la pantalla de estación consulta cada segundo y no se cierra sola. En el navegador el token se guarda en
  `localStorage` para que la pantalla en modo kiosko sobreviva a una recarga; el riesgo ante XSS se acota porque Angular
  escapa todo lo que muestra y el token vence e invalida al cerrar sesión. En producción puede moverse a una cookie HttpOnly.
- **Baja lógica (`Activo`):** `Item`, `Tarea` y `Estacion` tienen la columna `Activo`. Un ítem inactivo no recibe órdenes,
  una tarea o estación inactiva no recibe lotes y el botón de una estación inactiva no registra pulsaciones; el historial se conserva.
  Una estación con lotes pendientes no puede desactivarse. Eliminar un registro en uso responde 409.
- **Bitácora en producción:** además del bloqueo en el código, crear el usuario de MySQL de la aplicación con privilegios por tabla,
  sin `UPDATE` ni `DELETE` sobre `Bitacora_Evento` (prueba CS-05 del plan de seguridad).
- **Franjas punta:** 12:00–14:59 y 19:00–21:59 (configurable en `SHIFTOPS` de `config/settings.py`).
- **Dependencias de receta:** una modificación parcial (PATCH) toma del registro actual el campo que no se envía, y
  al buscar ciclos excluye la relación anterior (que dejará de existir); se rechazan ciclos, autodependencias y duplicados.
- **`Estacion.umbral_alerta_tiempo`:** segundos que un lote puede esperar en la cola antes de marcarse en naranjo.
- **Seguridad:** límite de intentos de inicio de sesión, cierre de sesión por inactividad, roles con el campo `rol` y permisos
  de Django REST Framework, importador estricto (tamaño, filas, tipos), solo ORM (sin SQL armado), neutralización de
  fórmulas en CSV, clave secreta obligatoria con DEBUG apagado y usuario de MySQL de mínimo privilegio.

## Limitaciones conocidas

- La integración real con el POS está como adaptador (`IntegracionPOS`, modo webhook sobre `POST /api/ordenes/` con la cuenta POS);
  no incluye tabla de equivalencias de códigos, número de orden único del POS ni anulaciones, que dependen del POS de cada local.
- Las pantallas se actualizan consultando la API cada 1–2 s (no hay WebSocket).
- Los gráficos son barras simples (HTML/CSS), sin librería externa.
- El rol POS no tiene pantallas: solo usa la API.
