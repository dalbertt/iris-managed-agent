import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.knowledge import INDEX_DIR, SOURCE


WORKER = """
import json
import sys
from pathlib import Path
from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings
from tools.knowledge import index_knowledge, search_knowledge

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

class FailingEmbeddings(Embeddings):
    def embed_documents(self, texts):
        raise RuntimeError("Falló la generación de embeddings.")

    def embed_query(self, text):
        raise RuntimeError("Falló la generación de embeddings.")

root = Path(sys.argv[1])
operation = sys.argv[2]
embeddings = FailingEmbeddings() if operation == "fail" else DeterministicFakeEmbedding(size=8)
if operation in ("index", "fail"):
    print(index_knowledge(root, embeddings))
else:
    docs = search_knowledge(root, embeddings, "horarios")
    print(json.dumps([{"text": doc.page_content, "source": doc.metadata["source"]} for doc in docs]))
"""


class KnowledgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / SOURCE
        self.source.parent.mkdir(parents=True)
        self.source.write_text(
            "# Salón\n\n## Horarios\n\nSábados de 10 a 14.\n\n"
            "## Cancelaciones\n\nAvisar con 24 horas.\n",
            encoding="utf-8",
        )

    def run_worker(self, operation: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", WORKER, str(self.root), operation],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def run_successfully(self, operation: str) -> str:
        result = self.run_worker(operation)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_index_persists_and_returns_sources(self) -> None:
        self.run_successfully("index")
        documents = json.loads(self.run_successfully("search"))

        self.assertTrue(any("Sábados de 10 a 14" in doc["text"] for doc in documents))
        self.assertTrue(all(doc["source"] == SOURCE.as_posix() for doc in documents))

    def test_changed_source_is_rejected_until_reindexed(self) -> None:
        self.run_successfully("index")
        self.source.write_text("# Salón\n\n## Horarios\n\nSábados cerrado.", encoding="utf-8")

        result = self.run_worker("search")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desactualizado", result.stderr)

        self.run_successfully("index")
        documents = json.loads(self.run_successfully("search"))
        self.assertTrue(any("Sábados cerrado" in doc["text"] for doc in documents))
        self.assertFalse(any("10 a 14" in doc["text"] for doc in documents))

    def test_failed_index_does_not_activate_partial_collection(self) -> None:
        self.run_successfully("index")
        manifest_path = self.root / INDEX_DIR / "index.json"
        original = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.source.write_text("# Salón\n\n## Horarios\n\nCerrado.", encoding="utf-8")

        result = self.run_worker("fail")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("embeddings", result.stderr)
        self.assertEqual(original, json.loads(manifest_path.read_text(encoding="utf-8")))
        result = self.run_worker("search")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desactualizado", result.stderr)

    def test_missing_index_and_empty_document_are_explicit_errors(self) -> None:
        result = self.run_worker("search")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No hay índice", result.stderr)
        self.source.write_text("   ", encoding="utf-8")
        result = self.run_worker("index")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("vacío", result.stderr)


if __name__ == "__main__":
    unittest.main()
