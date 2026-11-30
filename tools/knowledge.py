import argparse
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from langchain.tools import tool
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

SOURCE = Path("data") / "knowledge" / "salon.md"
INDEX_DIR = ".iris-chroma"
EMBEDDING_MODEL = "text-embedding-3-small"


def project_root() -> Path:
    value = os.environ.get("IRIS_KNOWLEDGE_ROOT")
    if not value:
        raise RuntimeError(
            "Falta IRIS_KNOWLEDGE_ROOT: configura la ruta absoluta del proyecto "
            "antes de indexar o iniciar el agente."
        )
    root = Path(value)
    if not root.is_absolute():
        raise ValueError("IRIS_KNOWLEDGE_ROOT debe ser una ruta absoluta.")
    return root


def read_source(root: Path) -> tuple[str, str]:
    content = (root / SOURCE).read_bytes()
    text = content.decode("utf-8")
    if not text.strip():
        raise ValueError(f"El documento {SOURCE} está vacío.")
    return text, hashlib.sha256(content).hexdigest()


def index_knowledge(root: Path, embeddings: Embeddings) -> int:
    text, digest = read_source(root)
    sections = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "documento"), ("##", "seccion"), ("###", "pregunta")],
        strip_headers=False,
    ).split_text(text)
    chunks = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100).split_documents(
        sections
    )
    if not chunks:
        raise ValueError(f"El documento {SOURCE} no contiene fragmentos para indexar.")
    for chunk in chunks:
        chunk.metadata["source"] = SOURCE.as_posix()

    index_dir = root / INDEX_DIR
    index_dir.mkdir(parents=True, exist_ok=True)
    collection_name = f"iris-{uuid4().hex}"
    store = Chroma(
        collection_name=collection_name,
        embedding_function=embeddings,
        persist_directory=str(index_dir),
    )
    store.add_documents(chunks)
    if read_source(root)[1] != digest:
        raise RuntimeError("El documento cambió durante la indexación; vuelve a ejecutarla.")

    manifest = {
        "collection": collection_name,
        "source_sha256": digest,
        "embedding_model": EMBEDDING_MODEL,
    }
    temporary = index_dir / f"index-{uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps(manifest), encoding="utf-8")
        temporary.replace(index_dir / "index.json")
    finally:
        temporary.unlink(missing_ok=True)
    return len(chunks)


def search_knowledge(root: Path, embeddings: Embeddings, query: str) -> list[Document]:
    if not query.strip():
        raise ValueError("La consulta de conocimiento no puede estar vacía.")
    _, digest = read_source(root)
    index_dir = root / INDEX_DIR
    manifest_path = index_dir / "index.json"
    if not manifest_path.is_file():
        raise RuntimeError("No hay índice de conocimiento; ejecuta el comando de indexación.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["source_sha256"] != digest or manifest["embedding_model"] != EMBEDDING_MODEL:
        raise RuntimeError("El índice de conocimiento está desactualizado; vuelve a indexar.")
    store = Chroma(
        collection_name=manifest["collection"],
        embedding_function=embeddings,
        persist_directory=str(index_dir),
        create_collection_if_not_exists=False,
    )
    results = store.similarity_search(query, k=4)
    if read_source(root)[1] != digest:
        raise RuntimeError("El documento cambió durante la búsqueda; vuelve a indexar.")
    return results


@tool
def buscar_conocimiento(consulta: str) -> str:
    """Busca información general del salón, como políticas y preguntas frecuentes."""
    documents = search_knowledge(
        project_root(), OpenAIEmbeddings(model=EMBEDDING_MODEL), consulta
    )
    if not documents:
        return "No se encontraron fragmentos de conocimiento."
    return "\n\n".join(
        f"Fuente: {doc.metadata['source']} | "
        f"Sección: {doc.metadata.get('pregunta', doc.metadata.get('seccion', 'General'))}\n"
        f"{doc.page_content}"
        for doc in documents
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Indexa el conocimiento del salón.")
    parser.add_argument("--index", action="store_true", required=True, help="Reconstruye el índice.")
    parser.parse_args()
    count = index_knowledge(project_root(), OpenAIEmbeddings(model=EMBEDDING_MODEL))
    print(f"Índice actualizado: {count} fragmentos.")


if __name__ == "__main__":
    main()
