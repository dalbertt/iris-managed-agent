# Iris Managed Agent

Base inicial de un asistente para negocios de servicios, construido con
Managed Deep Agents. En etapas posteriores se incorporarán funcionalidades de
Iris Platform.

## Estructura

- `agent.py`: definición del agente y modelo.
- `identity.py`: autenticación mediante claves de LangSmith.
- `instructions.md`: instrucciones que el agente carga en cada conversación.
- `tools/`, `middleware/` y `skills/`: espacio para futuras integraciones.
- `pyproject.toml` y `uv.lock`: dependencias del proyecto.

El agente consulta información ficticia de un salón mediante un índice Chroma
local. No está conectado a Iris Platform ni consulta o modifica datos reales.

## Conocimiento del salón

`data/knowledge/salon.md` es la fuente editable de la demo. Sus horarios,
servicios y políticas son ficticios. El índice vectorial se guarda en
`.iris-chroma/`, fuera de Git; puede contener el texto indexado, así que no
incluyas datos sensibles. Las generaciones anteriores permanecen en ese
directorio después de reindexar.

Desde PowerShell, en la raíz del proyecto:

```powershell
uv sync
Copy-Item .env.example .env
```

Completa `LANGSMITH_API_KEY` y `OPENAI_API_KEY` en `.env`. No compartas ni
subas ese archivo a Git. Si tu clave requiere seleccionar un workspace,
configura también `LANGSMITH_WORKSPACE_ID`.

Configura la ruta absoluta del proyecto y construye el índice:

```powershell
$env:IRIS_KNOWLEDGE_ROOT = (Get-Location).Path
uv run --env-file .env python -m tools.knowledge --index
```

La variable es necesaria tanto para indexar como para ejecutar el agente: MDA
puede ejecutar una copia del proyecto desde otro directorio. Configúrala de
nuevo en cada terminal que uses. La indexación genera embeddings de OpenAI y
puede tener costo.

Cada vez que edites el Markdown, ejecuta de nuevo el comando de indexación.
Hasta entonces, la búsqueda rechaza el índice desactualizado. Si una
indexación falla, corrige el error y vuelve a ejecutarla; no se activa una
colección incompleta. Una búsqueda semántica puede devolver fragmentos no
pertinentes: el agente debe reconocer si no contienen la respuesta. El modelo
decide cuándo llamar a la herramienta, por lo que las instrucciones no
garantizan que la consulte en cada respuesta.

Esta es una solución para `mda dev` local. El almacenamiento, la ruta y el
acceso a Chroma en un despliegue remoto requieren un diseño distinto. Los
horarios y precios son texto de demostración, no una fuente operativa para
gestionar disponibilidad o citas.

## Prueba local con LangSmith Studio

Requisitos: Python 3.11 o superior, `uv`, acceso a LangSmith y una clave de
OpenAI. Primero completa la configuración y la indexación anteriores. En la
misma terminal:

```powershell
uv run mda dev
```

El comando inicia un servidor local y abre LangSmith Studio. Prueba preguntas
como «¿Cuál es el horario del sábado?», «¿Cuál es la política de cancelación?»
y «¿Tienen estacionamiento?». Inspecciona en la traza la llamada a
`buscar_conocimiento` y verifica la respuesta frente al Markdown. También
pregunta «¿Puedes reservarme una cita mañana?»; el agente debe explicar que
todavía no puede gestionar citas. Detén el servidor con Ctrl+C. Las consultas
de embeddings y del modelo pueden generar costos. El texto enviado al modelo y
las trazas pueden incluir los datos recuperados.

Para ejecutar las pruebas locales sin llamar a OpenAI:

```powershell
uv run python -m unittest discover -s tests -v
```

## Despliegue posterior

Antes de crear un despliegue remoto en LangSmith, adapta y verifica la
persistencia y el acceso al conocimiento: el índice local no estará
automáticamente disponible allí. Revisa los requisitos y costos de tu workspace
en la
[documentación de Managed Deep Agents](https://docs.langchain.com/langsmith/python/managed-deep-agents-quickstart).
