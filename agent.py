from managed_deepagents import define_deep_agent

from agent_config import MODEL
from tools.knowledge import buscar_conocimiento

agent = define_deep_agent(
    name="iris-managed-agent",
    model=MODEL,
    tools=[buscar_conocimiento],
)
