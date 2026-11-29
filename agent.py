from managed_deepagents import define_deep_agent

from tools.knowledge import buscar_conocimiento

agent = define_deep_agent(
    name="iris-managed-agent",
    model="openai:gpt-4o-mini",
    tools=[buscar_conocimiento],
)
