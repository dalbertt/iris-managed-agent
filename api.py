from fastapi import FastAPI
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field, field_validator

from deep_agent import get_agent


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message", mode="before")
    @classmethod
    def strip_message(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ChatResponse(BaseModel):
    reply: str


app = FastAPI(title="Iris API - experimento local")


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    result = await get_agent().ainvoke(
        {"messages": [HumanMessage(content=request.message)]},
        config={"recursion_limit": 25},
    )
    message = result["messages"][-1]
    if not isinstance(message, AIMessage) or not message.text.strip():
        raise RuntimeError("El agente no devolvió una respuesta de texto.")
    return ChatResponse(reply=message.text)
