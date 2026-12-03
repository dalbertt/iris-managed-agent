import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, URL


def database_url() -> URL:
    password = os.environ.get("IRIS_POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("Falta IRIS_POSTGRES_PASSWORD en el entorno.")

    return URL.create(
        "postgresql+psycopg",
        username="iris",
        password=password,
        host=os.environ.get("IRIS_POSTGRES_HOST", "127.0.0.1"),
        port=int(os.environ.get("IRIS_POSTGRES_PORT", "55432")),
        database="iris_demo",
    )


def create_database_engine(*, connect_timeout: int | None = None) -> Engine:
    connect_args = {} if connect_timeout is None else {"connect_timeout": connect_timeout}
    return create_engine(database_url(), pool_pre_ping=True, connect_args=connect_args)
