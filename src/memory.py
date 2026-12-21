import hashlib
import json
from pathlib import Path
import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from chromadb.utils.embedding_functions import OllamaEmbeddingFunction

class _LocalHashEmbedding(EmbeddingFunction):
    def __call__(self, input: Documents) -> Embeddings:
        vectors: Embeddings = []
        for text in input:
            vec = [0.0] * 32
            for token in text.lower().split():
                idx = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16) % 32
                vec[idx] += 1.0
            norm = sum(v * v for v in vec) ** 0.5 or 1.0
            vectors.append([v / norm for v in vec])
        return vectors

class ErrorMemoryStore:
    def __init__(
        self,
        persist_dir: str = ".chroma_memory",
        embed_model: str = "nomic-embed-text",
        use_ollama: bool = True,
    ) -> None:
        self.client = chromadb.PersistentClient(path=persist_dir)
        self.embed_model = embed_model
        self.use_ollama = use_ollama
        self.collection = self._init_collection()

    def _init_collection(self):
        if self.use_ollama:
            try:
                ef = OllamaEmbeddingFunction(
                    url="http://localhost:11434/api/embeddings",
                    model_name=self.embed_model,
                    timeout=60,
                )
                return self.client.get_or_create_collection(
                    name="sql_error_memory",
                    embedding_function=ef,
                )
            except Exception:
                self.use_ollama = False
        return self._fallback_collection()

    def _fallback_collection(self):
        return self.client.get_or_create_collection(
            name="sql_error_memory_offline",
            embedding_function=_LocalHashEmbedding(),
        )

    @staticmethod
    def _make_id(question: str, fixed_sql: str) -> str:
        return hashlib.sha256(f"{question}::{fixed_sql}".encode("utf-8")).hexdigest()[:24]

    def record_fix(self, question: str, failed_sql: str, error_msg: str, fixed_sql: str, schema_context: str) -> None:
        doc_id = self._make_id(question, fixed_sql)
        document = (
            f"Question: {question}\n"
            f"Failed SQL: {failed_sql}\n"
            f"Database Error: {error_msg}\n"
            f"Corrected DuckDB SQL: {fixed_sql}"
        )
        metadata = {
            "question": question,
            "failed_sql": failed_sql,
            "error_msg": error_msg,
            "fixed_sql": fixed_sql,
            "schema_context": schema_context[:1500],
        }
        try:
            self.collection.upsert(ids=[doc_id], documents=[document], metadatas=[metadata])
        except Exception:
            self.use_ollama = False
            self.collection = self._fallback_collection()
            self.collection.upsert(ids=[doc_id], documents=[document], metadatas=[metadata])

    def retrieve_lessons(self, question: str, n_results: int = 3) -> list[dict]:
        try:
            count = self.collection.count()
            if count == 0:
                return []
            results = self.collection.query(query_texts=[question], n_results=min(n_results, count))
            metadatas = results.get("metadatas") or [[]]
            return metadatas[0]
        except Exception:
            self.use_ollama = False
            self.collection = self._fallback_collection()
            count = self.collection.count()
            if count == 0:
                return []
            results = self.collection.query(query_texts=[question], n_results=min(n_results, count))
            metadatas = results.get("metadatas") or [[]]
            return metadatas[0]

    def export_sft_jsonl(self, output_path: str = "data/sft_exports/duckdb_analyst_sft.jsonl") -> int:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        records = self.collection.get()
        metadatas = records.get("metadatas") or []

        written = 0
        with out_file.open("w", encoding="utf-8") as fh:
            for meta in metadatas:
                row = {
                    "instruction": (
                        "Write a single read-only DuckDB SELECT query to answer the user question. "
                        "Use clean_num(col) for currency strings and clean_date(col) for mixed date formats."
                    ),
                    "input": f"Schema:\n{meta.get('schema_context', '')}\n\nQuestion: {meta.get('question', '')}",
                    "output": meta.get("fixed_sql", ""),
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                written += 1
        return written
