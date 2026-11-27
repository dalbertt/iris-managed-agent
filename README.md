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

La versión inicial no está conectada a Iris Platform y no consulta ni modifica
datos reales.

## Prueba local con LangSmith Studio

Requisitos: Python 3.11 o superior, `uv`, acceso a LangSmith y una clave de
OpenAI. En PowerShell, desde la raíz del proyecto:

```powershell
uv sync
Copy-Item .env.example .env
```

Completa `LANGSMITH_API_KEY` y `OPENAI_API_KEY` en `.env`. Si tu clave requiere
seleccionar un workspace, configura también `LANGSMITH_WORKSPACE_ID`.
No compartas ni subas `.env` a Git.

```powershell
uv run mda dev
```

El comando inicia un servidor local y abre LangSmith Studio para interactuar
con él. Por ejemplo, pregunta: «¿Puedes reservarme una cita mañana?».
El agente debe explicar que todavía no puede gestionar citas. Detén el servidor
con Ctrl+C. El uso del modelo puede generar costos.

## Despliegue posterior

Cuando estés listo para crear un despliegue remoto en LangSmith, ejecuta
`uv run mda deploy` con las credenciales configuradas. Revisa antes los
requisitos y costos de tu workspace en la
[documentación de Managed Deep Agents](https://docs.langchain.com/langsmith/python/managed-deep-agents-quickstart).
