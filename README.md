# Iris Managed Agent

**Prueba de concepto. Versión experimental de [Iris](https://github.com/dalbertt/iris_platform) construido sobre LangChain Managed Deep Agents. No se mantiene más; ver `iris_platform` para el proyecto principal.**

Base inicial de un asistente para negocios de servicios con Deep Agents y
FastAPI. Studio se utiliza para desarrollo local y LangSmith para observar
trazas. El objetivo posterior es una demo pública autogestionada.

## Estructura

- `deep_agent.py`: creación del agente Deep Agents para API y Studio.
- `agent_config.py`: modelo configurado para el agente.
- `api.py`: API experimental local con FastAPI.
- `studio_agent.py` y `langgraph.json`: conexión del agente con Studio.
- `agent.py` e `identity.py`: configuración MDA anterior, conservada por ahora.
- `instructions.md`: instrucciones que el agente carga en cada conversación.
- `tools/knowledge.py`: indexación y búsqueda del conocimiento.
- `tools/availability.py`: consulta de disponibilidad para una hora concreta.
- `booking.py` y `tools/booking.py`: propuestas y reservas anónimas en Studio.
- `notifications.py`: envío de avisos de reserva a Telegram.
- `middleware/booking_approval.py`: resumen de la propuesta para aprobación.
- `tools/schedule.py`: consulta de solo lectura de horarios en PostgreSQL.
- `tools/services.py`: consulta de servicios activos en PostgreSQL.
- `business_time.py`: reloj UTC y validación de la zona horaria del negocio.
- `middleware/business_time.py`: contexto horario para cada llamada al modelo.
- `skills/`: espacio para futuras integraciones.
- `compose.yaml`: PostgreSQL local aislado para las siguientes etapas.
- `database.py` y `models.py`: conexión PostgreSQL y modelos operativos.
- `seed_services.py`: carga inicial del catálogo ficticio en PostgreSQL.
- `seed_business_schedule.py`: carga inicial de la zona horaria y horarios.
- `migrations/` y `alembic.ini`: migraciones versionadas de la base.
- `pyproject.toml` y `uv.lock`: dependencias del proyecto.

El agente puede consultar servicios, horarios y disponibilidad ficticios en
PostgreSQL, y políticas y FAQ mediante Chroma local. En Studio también puede
crear citas anónimas de demostración tras aprobación. No está conectado a Iris
Platform ni consulta o modifica datos reales.

## Preparación inicial

Desde PowerShell, en la raíz del proyecto:

```powershell
uv sync
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Completa `LANGSMITH_API_KEY`, `OPENAI_API_KEY` e `IRIS_POSTGRES_PASSWORD` en
`.env`. No compartas ni subas ese archivo a Git. Si tu clave requiere
seleccionar un workspace, configura también `LANGSMITH_WORKSPACE_ID`.
Puedes guardar `IRIS_KNOWLEDGE_ROOT` con una ruta absoluta entre comillas
simples, por ejemplo `IRIS_KNOWLEDGE_ROOT='C:\ruta\al\proyecto'`.

## PostgreSQL local

PostgreSQL almacena el catálogo, la configuración horaria y el modelo de citas
de la demo. Requiere Docker Desktop con el motor iniciado.

Añade a tu archivo `.env` una contraseña propia para el desarrollo local:

```text
IRIS_POSTGRES_PASSWORD=tu_contraseña_local
```

Sustituye el valor de ejemplo; no compartas ni subas el archivo. Desde
PowerShell, en la raíz:

```powershell
docker compose up -d
docker compose ps
docker compose exec postgres psql -U iris -d iris_demo -c "SELECT current_database();"
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic current
```

Compose crea un contenedor PostgreSQL 16 y un volumen propio del proyecto.
La base se llama `iris_demo` y el usuario inicial es `iris`. El puerto del
equipo es `55432`, accesible solo desde `127.0.0.1`; dentro del contenedor
PostgreSQL escucha en `5432`. El healthcheck indica si el servidor acepta
conexiones, no si los futuros modelos o datos existen.

### Modelo y migraciones

`models.py` define `Service`: nombre, descripción opcional, precio, moneda,
duración en minutos y estado activo. PostgreSQL almacena el precio con dos
decimales y exige nombre no vacío, precio no negativo, moneda de tres letras
mayúsculas y duración positiva. El formato de moneda no comprueba por sí solo
que el código exista. Los servicios nuevos están activos por defecto.

SQLAlchemy describe el modelo; Psycopg conecta Python con PostgreSQL;
Alembic aplica los cambios del esquema. La migración inicial en `migrations/`
crea la tabla `services`. `alembic upgrade head` aplica las migraciones
pendientes y `alembic current` muestra la versión instalada. Cambiar el modelo
no actualiza la base automáticamente: los cambios futuros requieren una
migración revisada.

### Carga inicial de servicios

Después de aplicar la migración, carga los tres servicios ficticios:

```powershell
uv run --env-file .env python -m seed_services
```

El script inserta nombre, precio, moneda y duración en una transacción;
PostgreSQL asigna el estado activo por defecto. Solo funciona si la tabla
`services` está vacía: si ya contiene datos, falla sin modificarlos. No
sincroniza ni actualiza servicios existentes; no es una migración.

`listar_servicios` consulta la tabla al ejecutarse y devuelve únicamente los
servicios activos, con identificador, nombre, descripción opcional, precio,
moneda y duración.
Una lista vacía significa que no hay servicios activos; un error de conexión
no se convierte en una lista vacía. La herramienta es de solo lectura y no
permite al modelo escribir SQL arbitrario. El modelo decide si la llama, por
lo que las instrucciones por sí solas no garantizan su uso.

Si falla la conexión, la ejecución puede terminar con un error en lugar de una
respuesta del agente. En una prueba local con PostgreSQL inaccesible el error
tardó más de dos minutos; aún no se ha configurado ni verificado un límite de
tiempo para esta operación.

Los servicios y precios ya no se mantienen en el Markdown. Al cambiar un
servicio en PostgreSQL no hay que reindexar Chroma; el catálogo se consulta
de nuevo cuando el agente llama a la herramienta.

### Horario del negocio: consulta de solo lectura

`business_settings` guarda la zona horaria IANA `America/Montevideo`.
`weekly_hours` guarda una fila por franja y día ISO (lunes = 1, domingo = 7),
con horas locales sin fecha ni offset. Las excepciones por fecha pueden marcar
un cierre (sin franjas asociadas) o reemplazar el horario habitual con una o más
franjas. Los intervalos incluyen la apertura y excluyen el cierre
(`[inicio, fin)`). Esta estructura no crea ni calcula turnos.

Después de aplicar la migración, carga los datos ficticios:

```powershell
uv run --env-file .env python -m seed_business_schedule
```

El script carga lunes a viernes de 10:00 a 19:00 y sábado de 10:00 a 14:00;
la ausencia de filas representa el domingo cerrado. Solo carga si las tablas de
configuración y horario semanal están vacías, y falla sin modificar datos
existentes. No crea excepciones de calendario.

`consultar_horarios` consulta PostgreSQL. Sin fecha devuelve las siete jornadas
y las excepciones registradas; con una fecha `YYYY-MM-DD` calcula el horario
efectivo de ese día. Una excepción reemplaza el horario semanal; sin franjas
significa cerrado. Las horas siempre son locales a la zona horaria del negocio.
La herramienta consulta apertura; no calcula disponibilidad ni gestiona citas.

### Consulta de disponibilidad

Antes de cada llamada al modelo, un middleware lee la zona horaria del negocio
en PostgreSQL, convierte la hora actual UTC y añade la fecha y hora locales al
prompt. Así el modelo dispone de una referencia para interpretar «hoy» o
«mañana», aunque puede equivocarse y sus instrucciones no garantizan su uso.
Si falla la conexión, se registra el error y se proporciona UTC indicando que
la zona local es desconocida; no debe interpretarse UTC como hora del negocio.
Las herramientas de horarios y disponibilidad siguen necesitando PostgreSQL.
Una configuración ausente o zona inválida produce un error explícito.
El middleware limita el establecimiento de la conexión a 5 segundos; no limita
el tiempo de una consulta que se bloquee después de conectar. Las herramientas
mantienen sus propios límites actuales.

`consultar_disponibilidad` recibe el identificador de un servicio activo,
una fecha local `YYYY-MM-DD` y una hora local `HH:MM`. Calcula el fin usando
la duración del servicio, comprueba el horario efectivo y las excepciones, y
rechaza solapamientos con citas confirmadas. Las citas canceladas no bloquean;
una cita puede terminar justo cuando empieza otra o cuando cierra el salón.
Se admiten horas concretas como 10:07, sin descansos ni sugerencias automáticas.

Solo admite inicios futuros hasta el final de la fecha local actual más 30 días.
El reloj se consulta en UTC y se convierte a la zona IANA configurada para el
negocio, independientemente de la zona del servidor. Horas locales ambiguas o
inexistentes, zonas no disponibles y franjas solapadas se rechazan con un error
explícito. `tzdata` provee datos IANA en entornos que no los incluyen.
Las lecturas de una consulta usan una instantánea coherente de PostgreSQL.

**Consultar no reserva:** el horario puede ocuparse después de la respuesta.
La tool de disponibilidad no escribe citas.

### Reserva anónima en Studio

En Studio, `preparar_reserva` comprueba la franja y guarda una propuesta
anónima, válida durante 15 minutos. La propuesta no ocupa la agenda. Para
`agendar_cita`, Deep Agents interrumpe la ejecución y Studio muestra el
servicio, inicio, fin, duración y zona procedentes de la propuesta preparada.
Solo se permite aprobar o rechazar; para cambiar datos hay que preparar y
aprobar otra propuesta. La aprobación es mediante los controles de Studio, no
simplemente enviando «sí» como un nuevo mensaje.

Al aprobar, se vuelven a validar horario, servicio y disponibilidad; si los
datos aprobados cambiaron o la propuesta venció, no se crea la cita. La
creación y el vínculo con la propuesta se confirman en una transacción. Un
reintento de la misma propuesta devuelve la misma cita, y la restricción de
PostgreSQL protege ante reservas simultáneas. Un interbloqueo de PostgreSQL
se reintenta una vez; si vuelve a fallar, el error no se oculta.

Las propuestas no aprobadas o vencidas permanecen en la base: todavía no hay
limpieza automática. La protección no coordina cambios simultáneos de horarios,
zona o servicios realizados por un administrador. No hay usuarios ni propiedad:
todas las citas comparten la agenda de prueba. No se admiten datos personales,
cancelación ni reprogramación. Esta función no está habilitada en la API y no
es apropiada para uso público o datos reales.

### Avisos de citas por Telegram

Configura en `.env` el token del bot como `IRIS_TELEGRAM_BOT_TOKEN` y el
identificador del chat privado como `IRIS_TELEGRAM_CHAT_ID`. No compartas
esos valores. Inicia una conversación con el bot; puedes consultar el chat
con [getUpdates](https://core.telegram.org/bots/api#getupdates) desde tu
entorno local sin publicar la URL con el token ni los mensajes devueltos.
Si el bot tiene un webhook activo, `getUpdates` no funciona hasta retirarlo.
Reinicia Studio después de cambiar la configuración.

Al crear una cita se guarda el evento en la misma transacción; después del
commit se intenta enviar un mensaje con el servicio y el horario. El envío
tiene un timeout de 5 segundos. Telegram solo se llama una vez por evento:
repetir la confirmación no reenvía ni crea otro evento. No hay worker ni
reintento automático. Si falta la configuración o falla el envío, la cita
sigue confirmada y el resultado de la tool indica el estado del aviso.

Los estados de `notification_events` son `pending` (pendiente de envío),
`sending` (intento iniciado), `sent` (Telegram lo aceptó), `failed` (fallo
conocido) y `unknown` (resultado incierto). Si el proceso termina durante el
envío, `sending` también debe tratarse como incierto. Ante un timeout Telegram
podría haber recibido el mensaje; revisa antes de reenviar manualmente.
No se garantiza la entrega ni la lectura y no se proporciona un comando de
reenvío automático. Para revisar eventos sin revelar credenciales:

```powershell
docker compose exec postgres psql -U iris -d iris_demo -c "SELECT id, appointment_id, status, error_code FROM notification_events ORDER BY id DESC;"
```

### Modelo de citas

La tabla `appointments` vincula cada cita a un servicio y guarda inicio, fin
y creación como `timestamptz`, además del estado explícito `confirmed` o
`cancelled`. Los instantes de inicio y fin mantienen la duración de la cita
aunque posteriormente cambie la duración del servicio. PostgreSQL exige un
servicio existente y un intervalo finito y positivo. No crea citas ficticias.

Una restricción de exclusión GiST impide que dos citas confirmadas se solapen,
incluso si se insertan simultáneamente. Se usa `[inicio, fin)`, de modo que
dos citas contiguas son válidas; las canceladas no ocupan agenda.
Esta restricción no comprueba horarios, servicio activo ni confirmación del
usuario. La reserva anónima está disponible solo en Studio; aún no hay
cancelación ni autorización por sesión. No es seguro habilitar escrituras
públicas con solo este modelo.

`database.py` lee la contraseña del entorno y construye la conexión sin
incluirla en el código. Por defecto utiliza la base y el usuario de Compose en
`127.0.0.1:55432`; `IRIS_POSTGRES_HOST` e `IRIS_POSTGRES_PORT` permiten cambiar
el destino cuando corresponda. Para ejecutar las pruebas de PostgreSQL contra
esta base local, después de aplicar la migración:

```powershell
$env:IRIS_TEST_DATABASE = "1"
uv run --env-file .env python -m unittest discover -s tests -v
Remove-Item Env:IRIS_TEST_DATABASE
```

Las pruebas usan transacciones revertidas; la prueba de concurrencia crea y
elimina su propio esquema aislado. No cargan datos permanentes. Sin
`IRIS_TEST_DATABASE=1`, las pruebas de integración se omiten explícitamente.

Para detener el contenedor sin borrar los datos:

```powershell
docker compose down
```

El volumen permanece al detener o recrear el contenedor. No uses
`docker compose down -v` si quieres conservarlo. La imagen aplica usuario,
base y contraseña iniciales solo al crear un volumen vacío; cambiar la
contraseña en `.env` después no modifica la contraseña existente en la base.
Esta configuración es para desarrollo local, no para el VPS.

## Conocimiento del salón

`data/knowledge/salon.md` es la fuente editable de políticas y FAQ ficticias de
la demo; los horarios se consultan desde PostgreSQL. El índice vectorial se
guarda en `.iris-chroma/`, fuera de Git; puede contener el texto indexado, así
que no incluyas datos sensibles. Las generaciones anteriores permanecen en ese
directorio después de reindexar.

Configura la ruta absoluta del proyecto y construye el índice:

```powershell
$env:IRIS_KNOWLEDGE_ROOT = (Get-Location).Path
uv run --env-file .env python -m tools.knowledge --index
```

La variable es necesaria tanto para indexar como para ejecutar el agente.
Puedes definirla en `.env` con una ruta absoluta o establecerla en cada terminal
como arriba. La indexación genera embeddings de OpenAI y puede tener costo.

Cada vez que edites el Markdown, ejecuta de nuevo el comando de indexación.
Hasta entonces, la búsqueda rechaza el índice desactualizado. Si una
indexación falla, corrige el error y vuelve a ejecutarla; no se activa una
colección incompleta. Una búsqueda semántica puede devolver fragmentos no
pertinentes: el agente debe reconocer si no contienen la respuesta. El modelo
decide cuándo llamar a la herramienta, por lo que las instrucciones no
garantizan que la consulte en cada respuesta.

Esta es una solución para ejecución local. El almacenamiento, la ruta y el
acceso a Chroma en un despliegue remoto requieren un diseño y pruebas. Los
horarios se retiraron del Markdown y el índice se reconstruyó; PostgreSQL es
ahora la fuente para responder sobre horas de apertura y disponibilidad.
En Studio se pueden crear citas anónimas de demostración tras aprobación;
todavía no se pueden consultar, cancelar ni reprogramar.

## Experimento: API local y trazas

La API y Studio usan la definición de `create_deep_agent` en `deep_agent.py`,
con el mismo modelo, instrucciones y herramientas de conocimiento, catálogo y
horarios. Studio habilita además las herramientas de reserva y su interrupción;
la API no. Son procesos separados y no comparten conversaciones. En la API
cada solicitud es independiente: **todavía no hay historial ni sesiones**.

Esta API es solo para pruebas en tu equipo: no tiene autenticación, límites de
abuso ni protección de datos para visitantes. **No la expongas a Internet**.
No hay frontend ni agenda. El agente puede disponer también de herramientas
predeterminadas de Deep Agents; las instrucciones no son un control de seguridad.

Primero configura las claves y comprueba que el índice esté actualizado, como
se indica arriba. Para iniciar la API con trazas en un proyecto local de
LangSmith, desde PowerShell en la raíz:

```powershell
$env:IRIS_KNOWLEDGE_ROOT = (Get-Location).Path
$env:LANGSMITH_TRACING = "true"
$env:LANGSMITH_PROJECT = "iris-api-local"
uv run --env-file .env python -m uvicorn api:app --host 127.0.0.1 --port 8001
```

Abre `http://127.0.0.1:8001/docs`, despliega `POST /chat`, pulsa **Try it
out** y envía este cuerpo con **Execute**:

```json
{"message": "¿Cuál es el horario del sábado?"}
```

La respuesta contiene `reply`. En LangSmith, abre el proyecto
`iris-api-local` y busca la traza `iris-local-api`; dentro puedes inspeccionar
las llamadas al modelo y, si el agente la utilizó, `consultar_horarios`.
Compara su resultado con `weekly_hours` en PostgreSQL. El modelo decide cuándo
usar la herramienta: el resultado puede variar entre ejecuciones.

Para repetir sin enviar trazas, detén el servidor con Ctrl+C y vuelve a
iniciarlo después de establecer:

```powershell
$env:LANGSMITH_TRACING = "false"
uv run --env-file .env python -m uvicorn api:app --host 127.0.0.1 --port 8001
```

La API sigue necesitando OpenAI para modelo y embeddings: desactivar trazas no
evita enviarles la consulta y el conocimiento recuperado ni elimina su costo.
Solo usa datos ficticios; no pongas credenciales ni datos personales en las
preguntas. Si aparece un error, revisa la terminal del servidor; no se devuelve
una respuesta de éxito ante un fallo.

Con las versiones actuales se verificó una consulta real con trazas en
`iris-api-local`, incluyendo `buscar_conocimiento`, y otra con trazas
desactivadas que no añadió registros a ese proyecto. La documentación oficial
actual también describe el direccionamiento por ID y entorno de agente:
[observabilidad de LangChain](https://docs.langchain.com/oss/python/langchain/observability).

## Desarrollo local con LangSmith Studio

Requisitos: Python 3.11 o superior, `uv`, acceso a LangSmith y una clave de
OpenAI. Primero completa la configuración y la indexación anteriores. Inicia
el servidor local de LangGraph, desde PowerShell en la raíz:

```powershell
$env:PYTHONUTF8 = "1"
$env:IRIS_KNOWLEDGE_ROOT = (Get-Location).Path
$env:LANGSMITH_TRACING = "true"
$env:LANGSMITH_PROJECT = "iris-studio-local"
uv run langgraph dev
```

`langgraph dev` inicia un servidor de desarrollo local y abre Studio; no inicia
FastAPI. En Studio selecciona el agente `iris` y la vista **Chat**. Pregunta,
por ejemplo, «¿Cuál es la política de cancelación?». Abre los detalles de
`buscar_conocimiento` para comparar el resultado con el Markdown. En la vista
**Graph** puedes observar el ciclo entre modelo y herramientas; las trazas
también aparecen en el proyecto `iris-studio-local` de LangSmith.

En un thread nuevo, pregunta «¿Qué servicios ofrecen y cuánto cuestan?» y
revisa la llamada `listar_servicios` y su resultado en la traza. Compara los
datos con la tabla `services` en PostgreSQL. Pregunta también por el horario
del sábado y revisa `consultar_horarios`; para políticas se usa
`buscar_conocimiento`. La elección de herramienta y la respuesta pueden variar;
usa threads nuevos para evitar confundir respuestas anteriores con resultados
actuales.

Studio usa threads de su servidor de desarrollo para agrupar turnos; la API
FastAPI todavía no los usa. No se ha verificado la persistencia de esos threads
entre reinicios. El directorio local `.langgraph_api/` puede contener estado de
desarrollo y está excluido de Git; no lo uses para datos sensibles.

Detén el servidor con Ctrl+C. Las llamadas al modelo y a embeddings pueden
tener costo y las trazas pueden contener la conversación y datos recuperados.
`PYTHONUTF8` evita errores de codificación observados en la consola de Windows.
El servidor es solo para desarrollo, no debe exponerse como API pública.
Consulta la [guía oficial de Studio](https://docs.langchain.com/oss/python/langchain/studio)
para los detalles de la integración.

Para ejecutar las pruebas locales sin llamar a OpenAI:

```powershell
uv run python -m unittest discover -s tests -v
```

## Despliegue posterior

El despliegue público requiere diseñar y verificar persistencia, red,
sesiones, privacidad, seguridad y límites de uso. La API experimental no está
lista para ello y el índice local no estará disponible automáticamente en otro
entorno.
