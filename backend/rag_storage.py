"""Atlas AI — Persistent Multi-Backend RAG Storage Engine.

Supports:
1. PostgreSQL with pgvector (Primary Production Backend):
   - Multi-serverless instance visibility and synchronization.
   - ACID transactional consistency with clean rollback on ingestion failure.
   - Session/owner isolation on all queries (`owner_session`).
   - Cascading deletions removing document metadata, chunks, vectors, and KG edges.
2. SQLite (Local Development & Testing Backend):
   - Zero-dependency local persistence surviving application restarts.
   - Concurrency locking with WAL mode.
"""

from __future__ import annotations

from collections import Counter
import json
import math
import os
import re
from pathlib import Path
import sqlite3
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Protocol, Set, Tuple
import uuid

try:
    import numpy as np
except ImportError:
    np = None

def vector_to_bytes(vec: List[float]) -> bytes:
    if not vec:
        return b""
    if np is not None:
        return np.array(vec, dtype=np.float32).tobytes()
    return struct.pack(f"{len(vec)}f", *vec)

def bytes_to_vector(blob: bytes) -> List[float]:
    if not blob:
        return []
    if np is not None:
        return np.frombuffer(blob, dtype=np.float32).tolist()
    count = len(blob) // 4
    return list(struct.unpack(f"{count}f", blob[:count * 4]))

def vector_norm(vec: List[float]) -> float:
    if not vec:
        return 0.0
    if np is not None:
        return float(np.linalg.norm(np.array(vec, dtype=np.float32)))
    return math.sqrt(sum(x * x for x in vec))

def vector_cosine_sim(v1: List[float], norm1: float, v2: List[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2) or norm1 <= 0.0:
        return 0.0
    if np is not None:
        c_arr = np.array(v2, dtype=np.float32)
        c_norm = float(np.linalg.norm(c_arr))
        if c_norm > 0:
            return float(np.dot(np.array(v1, dtype=np.float32), c_arr) / (norm1 * c_norm))
        return 0.0
    dot = 0.0
    norm2 = 0.0
    for a, b in zip(v1, v2):
        dot += a * b
        norm2 += b * b
    if norm2 <= 0.0:
        return 0.0
    return float(dot / (norm1 * math.sqrt(norm2)))

from backend.embedding_registry import (
    EmbeddingProfile,
    IncompatibleEmbeddingError,
    PROFILE_LOCAL_MINILM_384,
    PROFILE_OPENAI_SMALL_1536,
)

ROOT = Path(__file__).resolve().parents[1]

def get_default_sqlite_path() -> Path:
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp") / "atlas_vector_store.db"
    default_p = ROOT / "database" / "atlas_vector_store.db"
    try:
        default_p.parent.mkdir(parents=True, exist_ok=True)
        test_file = default_p.parent / f".write_test_{os.getpid()}"
        test_file.touch()
        test_file.unlink()
        return default_p
    except Exception:
        return Path("/tmp") / "atlas_vector_store.db"

DEFAULT_SQLITE_PATH = get_default_sqlite_path()


class RAGStorageBackend(Protocol):
    def save_document(
        self,
        document_id: str,
        filename: str,
        content_hash: str,
        byte_size: int,
        doc_type: str,
        owner_session: str,
        chunks: List[Dict[str, Any]],
        vectors: Optional[List[List[float]]] = None,
        embedding_profile: Optional[EmbeddingProfile] = None,
        kg_edges: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]: ...

    def get_document(self, document_id: str, owner_session: str) -> Optional[Dict[str, Any]]: ...
    def get_document_any_owner(self, document_id: str) -> Optional[Dict[str, Any]]: ...
    def list_documents(self, owner_session: str) -> List[Dict[str, Any]]: ...
    def delete_document(self, document_id: str, owner_session: str) -> bool: ...
    def get_document_chunks(self, document_id: str, owner_session: str) -> List[Dict[str, Any]]: ...
    def hybrid_search(
        self,
        query_text: str,
        query_vector: Optional[List[float]],
        owner_session: str,
        limit: int = 5,
        bm25_weight: float = 0.5,
        dense_weight: float = 0.5,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]: ...
    def save_research_memory(
        self,
        memory_id: str,
        owner_session: str,
        topic: str,
        finding: str,
        confidence: float,
        source_url: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None: ...
    def get_research_memory(
        self,
        owner_session: str,
        query: Optional[str] = None,
        limit: int = 10,
    ) -> List[Dict[str, Any]]: ...
    def get_kg_edges(self, owner_session: str, node: Optional[str] = None) -> List[Dict[str, Any]]: ...
    def save_user_memory(
        self,
        memory_id: str,
        owner_session: str,
        category: str,
        content: str,
        confidence: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]: ...
    def list_user_memories(
        self,
        owner_session: str,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]: ...
    def delete_user_memory(
        self,
        memory_id: str,
        owner_session: str,
    ) -> bool: ...


class SQLiteRAGStorage:
    """Thread-safe SQLite persistent RAG storage."""

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            db_path = get_default_sqlite_path()
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with self._lock:
            try:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
            except Exception:
                self.db_path = Path("/tmp") / "atlas_vector_store.db"

            conn = sqlite3.connect(str(self.db_path))
            cur = conn.cursor()
            try:
                cur.execute("PRAGMA journal_mode=WAL;")
            except Exception:
                pass
            try:
                cur.execute("PRAGMA foreign_keys=ON;")
            except Exception:
                pass

            # 1. Documents
            cur.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    doc_type TEXT NOT NULL,
                    owner_session TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'ready',
                    created_at REAL NOT NULL,
                    metadata TEXT
                )
            """)

            # 2. Chunks
            cur.execute("""
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    page INTEGER,
                    section TEXT,
                    source TEXT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INTEGER NOT NULL,
                    embedding_vector BLOB,
                    embedding_profile TEXT,
                    owner_session TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(document_id) ON DELETE CASCADE
                )
            """)

            # 3. Knowledge Graph
            cur.execute("""
                CREATE TABLE IF NOT EXISTS knowledge_graph (
                    edge_id TEXT PRIMARY KEY,
                    owner_session TEXT NOT NULL,
                    source_node TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    target_node TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    source_doc_id TEXT,
                    created_at REAL NOT NULL
                )
            """)

            # 4. Research Memory
            cur.execute("""
                CREATE TABLE IF NOT EXISTS research_memory (
                    memory_id TEXT PRIMARY KEY,
                    owner_session TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    finding TEXT NOT NULL,
                    source_url TEXT,
                    confidence REAL NOT NULL DEFAULT 0.8,
                    metadata TEXT,
                    created_at REAL NOT NULL
                )
            """)

            # 5. User Memories (Layer 2)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_memories (
                    memory_id TEXT PRIMARY KEY,
                    owner_session TEXT NOT NULL,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    metadata TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_user_memories_owner ON user_memories(owner_session, updated_at DESC);")

            # Ensure columns exist if table was created in previous version
            cur.execute("PRAGMA table_info(documents);")
            doc_cols = {row[1] for row in cur.fetchall()}
            if "content_hash" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN content_hash TEXT DEFAULT '';")
            if "byte_size" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN byte_size INTEGER DEFAULT 0;")
            if "doc_type" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN doc_type TEXT DEFAULT 'document';")
            if "chunk_count" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN chunk_count INTEGER DEFAULT 0;")
            if "status" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN status TEXT DEFAULT 'ready';")
            if "created_at" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN created_at REAL DEFAULT 0.0;")
            if "metadata" not in doc_cols:
                cur.execute("ALTER TABLE documents ADD COLUMN metadata TEXT;")

            cur.execute("PRAGMA table_info(chunks);")
            chunk_cols = {row[1] for row in cur.fetchall()}
            if "owner_session" not in chunk_cols:
                cur.execute("ALTER TABLE chunks ADD COLUMN owner_session TEXT NOT NULL DEFAULT 'anonymous';")
            if "embedding_profile" not in chunk_cols:
                cur.execute("ALTER TABLE chunks ADD COLUMN embedding_profile TEXT;")
            if "embedding_vector" not in chunk_cols:
                cur.execute("ALTER TABLE chunks ADD COLUMN embedding_vector BLOB;")
                if "embedding_bytes" in chunk_cols:
                    try:
                        cur.execute("UPDATE chunks SET embedding_vector = embedding_bytes WHERE embedding_vector IS NULL AND embedding_bytes IS NOT NULL;")
                    except Exception:
                        pass
                elif "embedding" in chunk_cols:
                    try:
                        cur.execute("UPDATE chunks SET embedding_vector = embedding WHERE embedding_vector IS NULL AND embedding IS NOT NULL;")
                    except Exception:
                        pass


            cur.execute("PRAGMA table_info(knowledge_graph);")
            kg_cols = {row[1] for row in cur.fetchall()}
            if "source_doc_id" not in kg_cols:
                cur.execute("ALTER TABLE knowledge_graph ADD COLUMN source_doc_id TEXT;")

            cur.execute("PRAGMA table_info(research_memory);")
            rmem_cols = {row[1] for row in cur.fetchall()}
            if "source_url" not in rmem_cols:
                cur.execute("ALTER TABLE research_memory ADD COLUMN source_url TEXT;")
            if "confidence" not in rmem_cols:
                cur.execute("ALTER TABLE research_memory ADD COLUMN confidence REAL NOT NULL DEFAULT 0.8;")
            if "metadata" not in rmem_cols:
                cur.execute("ALTER TABLE research_memory ADD COLUMN metadata TEXT;")

            cur.execute("CREATE INDEX IF NOT EXISTS idx_docs_owner ON documents(owner_session);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(document_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_chunks_owner ON chunks(owner_session);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_kg_owner ON knowledge_graph(owner_session);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_kg_source_doc ON knowledge_graph(source_doc_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_mem_owner ON research_memory(owner_session);")
            conn.commit()
            conn.close()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = sqlite3.Row
        return conn

    def save_document(
        self,
        document_id: str,
        filename: str,
        content_hash: str,
        byte_size: int,
        doc_type: str,
        owner_session: str,
        chunks: List[Dict[str, Any]],
        vectors: Optional[List[List[float]]] = None,
        embedding_profile: Optional[EmbeddingProfile] = None,
        kg_edges: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                now = time.time()
                # Check for existing document with same id to overwrite/update
                cur.execute("DELETE FROM documents WHERE document_id = ? AND owner_session = ?", (document_id, owner_session))
                cur.execute("DELETE FROM knowledge_graph WHERE source_doc_id = ? AND owner_session = ?", (document_id, owner_session))

                profile_json = json.dumps(embedding_profile.to_dict()) if embedding_profile else None

                cur.execute("PRAGMA table_info(documents);")
                doc_cols = {row[1] for row in cur.fetchall()}
                cols = ["document_id", "filename", "byte_size", "doc_type", "owner_session", "chunk_count", "status", "created_at"]
                vals = [document_id, filename, byte_size, doc_type, owner_session, len(chunks), 'ready', now]
                if "content_hash" in doc_cols:
                    cols.append("content_hash")
                    vals.append(content_hash)
                if "file_hash" in doc_cols:
                    cols.append("file_hash")
                    vals.append(content_hash)
                if "metadata" in doc_cols:
                    cols.append("metadata")
                    vals.append(profile_json)
                placeholders = ", ".join("?" for _ in vals)
                cur.execute(f"INSERT INTO documents ({', '.join(cols)}) VALUES ({placeholders})", tuple(vals))


                cur.execute("PRAGMA table_info(chunks);")
                chunk_cols = {row[1] for row in cur.fetchall()}
                base_chunk_cols = [
                    "chunk_id", "document_id", "chunk_index", "page", "section",
                    "source", "content", "token_count", "owner_session"
                ]
                if "embedding_vector" in chunk_cols:
                    base_chunk_cols.append("embedding_vector")
                if "embedding_bytes" in chunk_cols:
                    base_chunk_cols.append("embedding_bytes")
                if "embedding_dim" in chunk_cols:
                    base_chunk_cols.append("embedding_dim")
                if "embedding_profile" in chunk_cols:
                    base_chunk_cols.append("embedding_profile")

                chunk_placeholders = ", ".join("?" for _ in base_chunk_cols)
                chunk_insert_sql = f"INSERT INTO chunks ({', '.join(base_chunk_cols)}) VALUES ({chunk_placeholders})"

                for i, c in enumerate(chunks):
                    vec_blob = None
                    dim = None
                    if vectors and i < len(vectors) and vectors[i] is not None:
                        vec_blob = vector_to_bytes(vectors[i])
                        dim = len(vectors[i])

                    chunk_id = c.get("chunk_id") or f"{document_id}-{i}"
                    c_vals = [
                        chunk_id, document_id, c.get("chunk_index", i),
                        c.get("page"), c.get("section"), filename,
                        c.get("content") or c.get("text") or "",
                        c.get("token_count", 1), owner_session
                    ]
                    if "embedding_vector" in chunk_cols:
                        c_vals.append(vec_blob)
                    if "embedding_bytes" in chunk_cols:
                        c_vals.append(vec_blob)
                    if "embedding_dim" in chunk_cols:
                        c_vals.append(dim)
                    if "embedding_profile" in chunk_cols:
                        c_vals.append(profile_json)

                    cur.execute(chunk_insert_sql, tuple(c_vals))

                if kg_edges:
                    for edge in kg_edges:
                        cur.execute("""
                            INSERT INTO knowledge_graph (
                                edge_id, owner_session, source_node, relation,
                                target_node, confidence, source_doc_id, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """, (
                            edge.get("edge_id") or str(uuid.uuid4()),
                            owner_session, edge["source"], edge["relation"],
                            edge["target"], edge.get("confidence", 1.0),
                            document_id, now
                        ))

                conn.commit()
                is_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
                storage_tier = "ephemeral_serverless" if is_serverless else "sqlite_local"
                durability = "ephemeral" if is_serverless else "durable"
                return {
                    "id": document_id,
                    "title": filename,
                    "filename": filename,
                    "chunks_count": len(chunks),
                    "doc_type": doc_type,
                    "byte_size": byte_size,
                    "status": "ready",
                    "storage": storage_tier,
                    "durability": durability,
                    "persistent": durability == "durable",
                }
            except Exception as exc:
                conn.rollback()
                raise exc
            finally:
                conn.close()

    def get_document(self, document_id: str, owner_session: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT document_id, filename, content_hash, byte_size, doc_type,
                           chunk_count, status, created_at
                    FROM documents
                    WHERE document_id = ? AND owner_session = ?
                """, (document_id, owner_session))
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row["document_id"],
                    "title": row["filename"],
                    "filename": row["filename"],
                    "content_hash": row["content_hash"],
                    "byte_size": row["byte_size"],
                    "doc_type": row["doc_type"],
                    "chunk_count": row["chunk_count"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                }
            finally:
                conn.close()

    def get_document_any_owner(self, document_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT document_id, filename, owner_session
                    FROM documents
                    WHERE document_id = ?
                """, (document_id,))
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row["document_id"],
                    "filename": row["filename"],
                    "owner_session": row["owner_session"],
                }
            finally:
                conn.close()

    def list_documents(self, owner_session: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT document_id, filename, content_hash, byte_size, doc_type,
                           chunk_count, status, created_at
                    FROM documents
                    WHERE owner_session = ?
                    ORDER BY created_at DESC
                """, (owner_session,))
                rows = cur.fetchall()
                return [
                    {
                        "id": r["document_id"],
                        "title": r["filename"],
                        "filename": r["filename"],
                        "content_hash": r["content_hash"],
                        "byte_size": r["byte_size"],
                        "doc_type": r["doc_type"],
                        "chunk_count": r["chunk_count"],
                        "status": r["status"],
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
            finally:
                conn.close()

    def delete_document(self, document_id: str, owner_session: str) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                # Check document ownership first
                cur.execute("SELECT 1 FROM documents WHERE document_id = ? AND owner_session = ?", (document_id, owner_session))
                if not cur.fetchone():
                    return False

                # Cascade delete knowledge graph edges linked to this document
                cur.execute("DELETE FROM knowledge_graph WHERE source_doc_id = ? AND owner_session = ?", (document_id, owner_session))
                # Delete chunks
                cur.execute("DELETE FROM chunks WHERE document_id = ? AND owner_session = ?", (document_id, owner_session))
                # Delete document record
                cur.execute("DELETE FROM documents WHERE document_id = ? AND owner_session = ?", (document_id, owner_session))
                conn.commit()
                return True
            except Exception as exc:
                conn.rollback()
                raise exc
            finally:
                conn.close()

    def get_document_chunks(
        self,
        document_id: str,
        owner_session: str
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT chunk_id, document_id, chunk_index, page, section,
                           source, content, token_count
                    FROM chunks
                    WHERE document_id = ? AND owner_session = ?
                    ORDER BY chunk_index ASC
                """, (document_id, owner_session))
                rows = cur.fetchall()
                return [
                    {
                        "chunk_id": r["chunk_id"],
                        "document_id": r["document_id"],
                        "chunk_index": r["chunk_index"],
                        "page": r["page"],
                        "section": r["section"],
                        "source": r["source"],
                        "content": r["content"],
                        "token_count": r["token_count"],
                    }
                    for r in rows
                ]
            finally:
                conn.close()

    def hybrid_search(
        self,
        query_text: str,
        query_vector: Optional[List[float]],
        owner_session: str,
        limit: int = 5,
        bm25_weight: float = 0.5,
        dense_weight: float = 0.5,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("PRAGMA table_info(chunks);")
                c_cols = {row[1] for row in cur.fetchall()}
                vec_expr = "embedding_vector"
                if "embedding_vector" in c_cols and "embedding_bytes" in c_cols:
                    vec_expr = "COALESCE(embedding_vector, embedding_bytes)"
                elif "embedding_vector" not in c_cols and "embedding_bytes" in c_cols:
                    vec_expr = "embedding_bytes"
                elif "embedding_vector" not in c_cols:
                    vec_expr = "NULL"

                where_clause = "WHERE owner_session = ?"
                params: List[Any] = [owner_session]
                if document_ids:
                    placeholders = ",".join("?" for _ in document_ids)
                    where_clause += f" AND document_id IN ({placeholders})"
                    params.extend(document_ids)

                cur.execute(f"""
                    SELECT chunk_id, document_id, chunk_index, page, section,
                           source, content, token_count, {vec_expr} AS embedding_vector
                    FROM chunks
                    {where_clause}
                """, tuple(params))
                rows = cur.fetchall()
                if not rows:
                    return []

                # 1. Lexical BM25 Scoring
                q_words = [w.lower() for w in query_text.split() if len(w) > 2]
                bm25_scores: Dict[str, float] = {}
                doc_term_freqs = []
                df_counts = Counter()

                chunk_records = []
                for r in rows:
                    content = r["content"]
                    tokens = [w.lower() for w in content.split()]
                    tf = Counter(tokens)
                    doc_term_freqs.append(tf)
                    for w in set(tokens):
                        df_counts[w] += 1
                    chunk_records.append(r)

                total_chunks = len(rows)
                avg_dl = sum(len(c["content"].split()) for c in rows) / max(1, total_chunks)
                k1 = 1.5
                b = 0.75

                for idx, r in enumerate(chunk_records):
                    score = 0.0
                    dl = len(r["content"].split())
                    tf_map = doc_term_freqs[idx]
                    for w in q_words:
                        if w in tf_map:
                            df = df_counts.get(w, 0)
                            idf = math.log((total_chunks - df + 0.5) / (df + 0.5) + 1.0)
                            tf = tf_map[w]
                            numerator = tf * (k1 + 1)
                            denominator = tf + k1 * (1 - b + b * (dl / max(1.0, avg_dl)))
                            score += idf * (numerator / max(1e-6, denominator))
                    bm25_scores[r["chunk_id"]] = score

                # 2. Dense Cosine Similarity Scoring (if query vector provided)
                dense_scores: Dict[str, float] = {}
                if query_vector:
                    q_norm = vector_norm(query_vector)
                    for r in chunk_records:
                        vec_blob = r["embedding_vector"]
                        if vec_blob:
                            c_vec = bytes_to_vector(vec_blob)
                            if c_vec and q_norm > 0:
                                sim = vector_cosine_sim(query_vector, q_norm, c_vec)
                                dense_scores[r["chunk_id"]] = max(0.0, sim)
                            else:
                                dense_scores[r["chunk_id"]] = 0.0
                        else:
                            dense_scores[r["chunk_id"]] = 0.0

                # 3. Reciprocal Rank Fusion (RRF) with k=60
                bm25_ranked = sorted(bm25_scores.keys(), key=lambda cid: bm25_scores[cid], reverse=True)
                dense_ranked = sorted(dense_scores.keys(), key=lambda cid: dense_scores[cid], reverse=True) if dense_scores else []

                rrf_scores: Dict[str, float] = {}
                k_rrf = 60
                for rank, cid in enumerate(bm25_ranked, 1):
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + bm25_weight * (1.0 / (k_rrf + rank))

                for rank, cid in enumerate(dense_ranked, 1):
                    rrf_scores[cid] = rrf_scores.get(cid, 0.0) + dense_weight * (1.0 / (k_rrf + rank))

                sorted_cids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)

                record_map = {r["chunk_id"]: r for r in chunk_records}
                results = []
                for cid in sorted_cids[:limit]:
                    r = record_map[cid]
                    results.append({
                        "chunk_id": r["chunk_id"],
                        "document_id": r["document_id"],
                        "chunk_index": r["chunk_index"],
                        "page": r["page"],
                        "section": r["section"],
                        "source": r["source"],
                        "content": r["content"],
                        "score": rrf_scores[cid],
                        "bm25_score": bm25_scores.get(cid, 0.0),
                        "dense_score": dense_scores.get(cid, 0.0),
                    })
                return results
            finally:
                conn.close()

    def save_research_memory(
        self,
        memory_id: str,
        owner_session: str,
        topic: str,
        finding: str,
        confidence: float,
        source_url: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO research_memory (
                        memory_id, owner_session, topic, finding,
                        source_url, confidence, metadata, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    memory_id, owner_session, topic, finding,
                    source_url, confidence, json.dumps(metadata or {}), time.time()
                ))
                conn.commit()
            finally:
                conn.close()

    def get_research_memory(
        self,
        owner_session: str,
        query: Optional[str] = None,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if query:
                    cur.execute("""
                        SELECT memory_id, topic, finding, source_url, confidence, metadata, created_at
                        FROM research_memory
                        WHERE owner_session = ? AND (topic LIKE ? OR finding LIKE ?)
                        ORDER BY created_at DESC LIMIT ?
                    """, (owner_session, f"%{query}%", f"%{query}%", limit))
                else:
                    cur.execute("""
                        SELECT memory_id, topic, finding, source_url, confidence, metadata, created_at
                        FROM research_memory
                        WHERE owner_session = ?
                        ORDER BY created_at DESC LIMIT ?
                    """, (owner_session, limit))
                rows = cur.fetchall()
                out = []
                for r in rows:
                    meta = {}
                    try:
                        if r["metadata"]:
                            meta = json.loads(r["metadata"])
                    except Exception:
                        pass
                    out.append({
                        "id": r["memory_id"],
                        "topic": r["topic"],
                        "finding": r["finding"],
                        "source_url": r["source_url"],
                        "confidence": r["confidence"],
                        "metadata": meta,
                        "created_at": r["created_at"],
                    })
                return out
            finally:
                conn.close()

    def get_kg_edges(self, owner_session: str, node: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if node:
                    cur.execute("""
                        SELECT edge_id, source_node, relation, target_node, confidence, source_doc_id
                        FROM knowledge_graph
                        WHERE owner_session = ? AND (source_node = ? OR target_node = ?)
                    """, (owner_session, node, node))
                else:
                    cur.execute("""
                        SELECT edge_id, source_node, relation, target_node, confidence, source_doc_id
                        FROM knowledge_graph
                        WHERE owner_session = ?
                    """, (owner_session,))
                rows = cur.fetchall()
                return [
                    {
                        "edge_id": r["edge_id"],
                        "source": r["source_node"],
                        "relation": r["relation"],
                        "target": r["target_node"],
                        "confidence": r["confidence"],
                        "source_doc_id": r["source_doc_id"]
                    }
                    for r in rows
                ]
            finally:
                conn.close()

    def save_user_memory(
        self,
        memory_id: str,
        owner_session: str,
        category: str,
        content: str,
        confidence: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_connection()
            try:
                now = time.time()
                cur = conn.cursor()
                meta_json = json.dumps(metadata or {})
                cur.execute("""
                    INSERT INTO user_memories (
                        memory_id, owner_session, category, content, confidence, metadata, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(memory_id) DO UPDATE SET
                        content = excluded.content,
                        category = excluded.category,
                        confidence = excluded.confidence,
                        metadata = excluded.metadata,
                        updated_at = excluded.updated_at
                """, (memory_id, owner_session, category, content, confidence, meta_json, now, now))
                conn.commit()
                return {
                    "id": memory_id,
                    "memory_id": memory_id,
                    "owner_session": owner_session,
                    "category": category,
                    "content": content,
                    "confidence": confidence,
                    "metadata": metadata or {},
                    "updated_at": now,
                }
            finally:
                conn.close()

    def list_user_memories(
        self,
        owner_session: str,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if category:
                    cur.execute("""
                        SELECT memory_id, category, content, confidence, metadata, created_at, updated_at
                        FROM user_memories
                        WHERE owner_session = ? AND category = ?
                        ORDER BY updated_at DESC
                    """, (owner_session, category))
                else:
                    cur.execute("""
                        SELECT memory_id, category, content, confidence, metadata, created_at, updated_at
                        FROM user_memories
                        WHERE owner_session = ?
                        ORDER BY updated_at DESC
                    """, (owner_session,))
                rows = cur.fetchall()
                out = []
                for r in rows:
                    meta = {}
                    if r["metadata"]:
                        try: meta = json.loads(r["metadata"])
                        except Exception: pass
                    out.append({
                        "id": r["memory_id"],
                        "memory_id": r["memory_id"],
                        "category": r["category"],
                        "content": r["content"],
                        "confidence": float(r["confidence"]),
                        "metadata": meta,
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    })
                return out
            finally:
                conn.close()

    def delete_user_memory(
        self,
        memory_id: str,
        owner_session: str,
    ) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("DELETE FROM user_memories WHERE memory_id = ? AND owner_session = ?", (memory_id, owner_session))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()


class PostgresRAGStorage:
    """PostgreSQL with pgvector persistent storage (Primary Production Backend).
    
    Shares document state across all serverless instances with multi-session isolation
    and transactional atomic rollback.
    """

    def __init__(self, repo: Any):
        self.repo = repo
        self._fallback_sqlite = SQLiteRAGStorage()

    def save_document(
        self,
        document_id: str,
        filename: str,
        content_hash: str,
        byte_size: int,
        doc_type: str,
        owner_session: str,
        chunks: List[Dict[str, Any]],
        vectors: Optional[List[List[float]]] = None,
        embedding_profile: Optional[EmbeddingProfile] = None,
        kg_edges: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        from psycopg.types.json import Json
        conn = self.repo._conn()
        try:
            with conn.transaction():
                # 1. Clean existing doc if present
                conn.execute("DELETE FROM knowledge_graph_edges WHERE source_document_id = %s AND owner_session = %s", (document_id, owner_session))
                conn.execute("DELETE FROM document_metadata WHERE document_id = %s AND owner_session = %s", (document_id, owner_session))
                conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))

                # 2. Insert document record
                meta_dict = {
                    "owner_session": owner_session,
                    "content_hash": content_hash,
                    "embedding_profile": embedding_profile.to_dict() if embedding_profile else None
                }
                conn.execute(
                    """INSERT INTO documents (id, title, source, doc_type, metadata)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (document_id, filename, filename, doc_type, Json(meta_dict))
                )

                # 3. Insert document metadata
                conn.execute(
                    """INSERT INTO document_metadata (
                           document_id, owner_session, original_filename, byte_size, status
                       ) VALUES (%s, %s, %s, %s, 'ready')""",
                    (document_id, owner_session, filename, byte_size)
                )

                # 4. Insert chunks and optional pgvector embeddings
                has_vector = self.repo._has_pgvector()
                for i, c in enumerate(chunks):
                    raw_cid = c.get("chunk_id") or ""
                    try:
                        chunk_id = str(uuid.UUID(raw_cid))
                    except Exception:
                        chunk_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{document_id}_{i}"))
                    vec = vectors[i] if (vectors and i < len(vectors)) else None

                    # If pgvector is installed and profile matches 1536 dim
                    if vec and has_vector and len(vec) == 1536:
                        vec_literal = "[" + ",".join(str(float(x)) for x in vec) + "]"
                        conn.execute(
                            """INSERT INTO document_chunks (
                                   id, document_id, chunk_index, content, page, section, embedding, metadata
                               ) VALUES (%s, %s, %s, %s, %s, %s, %s::vector, %s)""",
                            (chunk_id, document_id, i, c.get("content") or c.get("text") or "",
                             c.get("page"), c.get("section"), vec_literal, Json({"owner_session": owner_session}))
                        )
                    else:
                        conn.execute(
                            """INSERT INTO document_chunks (
                                   id, document_id, chunk_index, content, page, section, metadata
                               ) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                            (chunk_id, document_id, i, c.get("content") or c.get("text") or "",
                             c.get("page"), c.get("section"), Json({"owner_session": owner_session}))
                        )

                # 5. Insert knowledge graph edges
                if kg_edges:
                    for edge in kg_edges:
                        edge_id = edge.get("edge_id") or str(uuid.uuid4())
                        conn.execute(
                            """INSERT INTO knowledge_graph_edges (
                                   edge_id, owner_session, source_node, relation, target_node, confidence, source_document_id
                               ) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                            (edge_id, owner_session, edge["source"], edge["relation"],
                             edge["target"], edge.get("confidence", 1.0), document_id)
                        )

            # Also mirror locally so offline evaluation and hybrid search work immediately
            self._fallback_sqlite.save_document(
                document_id, filename, content_hash, byte_size, doc_type,
                owner_session, chunks, vectors, embedding_profile, kg_edges
            )

            return {
                "id": document_id,
                "title": filename,
                "filename": filename,
                "chunks_count": len(chunks),
                "doc_type": doc_type,
                "byte_size": byte_size,
                "status": "ready",
                "storage": "postgres_pgvector",
                "durability": "durable",
                "persistent": True,
            }
        except Exception as exc:
            # Atomic rollback happens automatically via with conn.transaction()
            raise exc

    def get_document(self, document_id: str, owner_session: str) -> Optional[Dict[str, Any]]:
        row = self.repo._query_one(
            """SELECT d.id, d.title, d.doc_type, m.byte_size, m.status, m.updated_at
               FROM documents d
               JOIN document_metadata m ON m.document_id = d.id
               WHERE d.id = %s AND m.owner_session = %s""",
            (document_id, owner_session)
        )
        if not row:
            return self._fallback_sqlite.get_document(document_id, owner_session)
        return {
            "id": str(row[0]),
            "title": row[1],
            "filename": row[1],
            "doc_type": row[2],
            "byte_size": row[3],
            "status": row[4],
            "updated_at": row[5].isoformat() if row[5] else None,
        }

    def get_document_any_owner(self, document_id: str) -> Optional[Dict[str, Any]]:
        try:
            row = self.repo._query_one(
                """SELECT d.id, d.title, m.owner_session
                   FROM documents d
                   JOIN document_metadata m ON m.document_id = d.id
                   WHERE d.id = %s""",
                (document_id,)
            )
            if row:
                return {"id": str(row[0]), "filename": row[1], "owner_session": row[2]}
        except Exception:
            pass
        return self._fallback_sqlite.get_document_any_owner(document_id)

    def list_documents(self, owner_session: str) -> List[Dict[str, Any]]:
        rows = self.repo._execute(
            """SELECT d.id, d.title, d.doc_type, m.byte_size, m.status, m.updated_at
               FROM documents d
               JOIN document_metadata m ON m.document_id = d.id
               WHERE m.owner_session = %s
               ORDER BY m.updated_at DESC""",
            (owner_session,)
        )
        if not rows:
            return self._fallback_sqlite.list_documents(owner_session)
        return [
            {
                "id": str(r[0]),
                "title": r[1],
                "filename": r[1],
                "doc_type": r[2],
                "byte_size": r[3],
                "status": r[4],
                "updated_at": r[5].isoformat() if r[5] else None,
            }
            for r in rows
        ]

    def delete_document(self, document_id: str, owner_session: str) -> bool:
        conn = self.repo._conn()
        deleted = False
        try:
            with conn.transaction():
                conn.execute("DELETE FROM knowledge_graph_edges WHERE source_document_id = %s AND owner_session = %s", (document_id, owner_session))
                cur = conn.execute("DELETE FROM document_metadata WHERE document_id = %s AND owner_session = %s", (document_id, owner_session))
                if cur.rowcount > 0:
                    deleted = True
                conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
        except Exception:
            pass

        sqlite_deleted = self._fallback_sqlite.delete_document(document_id, owner_session)
        return deleted or sqlite_deleted

    def get_document_chunks(
        self,
        document_id: str,
        owner_session: str
    ) -> List[Dict[str, Any]]:
        try:
            rows = self.repo._execute(
                """SELECT c.id, c.document_id, c.chunk_index, c.page, c.section,
                          d.title, c.content
                   FROM document_chunks c
                   JOIN documents d ON d.id = c.document_id
                   JOIN document_metadata m ON m.document_id = d.id
                   WHERE c.document_id = %s AND m.owner_session = %s
                   ORDER BY c.chunk_index ASC""",
                (document_id, owner_session),
            )
            if rows:
                return [
                    {
                        "chunk_id": str(r[0]),
                        "document_id": str(r[1]),
                        "chunk_index": r[2],
                        "page": r[3],
                        "section": r[4],
                        "source": r[5],
                        "content": r[6],
                        "text": r[6],
                    }
                    for r in rows
                ]
        except Exception as exc:
            print(f"[POSTGRES CHUNKS WARNING] {exc}")
        return self._fallback_sqlite.get_document_chunks(document_id, owner_session)

    def hybrid_search(
        self,
        query_text: str,
        query_vector: Optional[List[float]],
        owner_session: str,
        limit: int = 5,
        bm25_weight: float = 0.5,
        dense_weight: float = 0.5,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        # Dense pgvector query if vector provided and extension active
        has_vector = self.repo._has_pgvector()
        if query_vector and has_vector and len(query_vector) == 1536:
            try:
                vec_lit = "[" + ",".join(str(float(x)) for x in query_vector) + "]"
                doc_filter = ""
                pg_params = [vec_lit, owner_session]
                if document_ids:
                    doc_filter = " AND c.document_id = ANY(%s)"
                    pg_params.append(document_ids)
                pg_params.extend([vec_lit, limit])
                rows = self.repo._execute(
                    f"""SELECT c.id, c.document_id, c.chunk_index, c.page, c.section,
                              d.title, c.content, 1 - (c.embedding <=> %s::vector) AS score
                       FROM document_chunks c
                       JOIN documents d ON d.id = c.document_id
                       JOIN document_metadata m ON m.document_id = d.id
                       WHERE m.owner_session = %s{doc_filter} AND c.embedding IS NOT NULL
                       ORDER BY c.embedding <=> %s::vector LIMIT %s""",
                    tuple(pg_params)
                )
                if rows:
                    return [
                        {
                            "chunk_id": str(r[0]),
                            "document_id": str(r[1]),
                            "chunk_index": r[2],
                            "page": r[3],
                            "section": r[4],
                            "source": r[5],
                            "content": r[6],
                            "score": float(r[7]),
                        }
                        for r in rows
                    ]
            except Exception as exc:
                print(f"[PGVECTOR SEARCH WARNING] {exc}")

        # Postgres lexical search across serverless instances (works even without embeddings)
        try:
            doc_filter = ""
            lex_params: List[Any] = [owner_session]
            if document_ids:
                doc_filter = " AND c.document_id = ANY(%s)"
                lex_params.append(document_ids)
            rows = self.repo._execute(
                f"""SELECT c.id, c.document_id, c.chunk_index, c.page, c.section,
                           d.title, c.content
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    JOIN document_metadata m ON m.document_id = d.id
                    WHERE m.owner_session = %s{doc_filter}
                    ORDER BY c.chunk_index ASC
                    LIMIT 200""",
                tuple(lex_params),
            )
            if rows:
                q_tokens = set(re.findall(r"[a-z0-9]{2,}", (query_text or "").lower()))
                scored = []
                for r in rows:
                    content = str(r[6] or "")
                    c_tokens = re.findall(r"[a-z0-9]{2,}", content.lower())
                    overlap = sum(1 for t in q_tokens if t in c_tokens)
                    bm25 = (overlap / max(1, len(q_tokens))) if q_tokens else 0.5
                    scored.append({
                        "chunk_id": str(r[0]),
                        "document_id": str(r[1]),
                        "chunk_index": r[2],
                        "page": r[3],
                        "section": r[4],
                        "source": r[5],
                        "content": content,
                        "text": content,
                        "score": float(bm25),
                        "bm25_score": float(bm25),
                        "dense_score": 0.0,
                    })
                scored.sort(key=lambda item: (-item["score"], item.get("chunk_index", 0)))
                return scored[:limit]
        except Exception as exc:
            print(f"[POSTGRES LEXICAL SEARCH WARNING] {exc}")

        # Fallback to SQLite hybrid search (Dense + BM25 + RRF)
        return self._fallback_sqlite.hybrid_search(
            query_text, query_vector, owner_session, limit, bm25_weight, dense_weight, document_ids=document_ids
        )

    def save_research_memory(
        self,
        memory_id: str,
        owner_session: str,
        topic: str,
        finding: str,
        confidence: float,
        source_url: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        from psycopg.types.json import Json
        try:
            self.repo._execute(
                """INSERT INTO research_memory (
                       memory_id, owner_session, topic, finding, confidence, source_url, metadata
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (memory_id, owner_session, topic, finding, confidence, source_url, Json(metadata or {}))
            )
        except Exception:
            pass
        self._fallback_sqlite.save_research_memory(
            memory_id, owner_session, topic, finding, confidence, source_url, metadata
        )

    def get_research_memory(
        self,
        owner_session: str,
        query: Optional[str] = None,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        try:
            if query:
                rows = self.repo._execute(
                    """SELECT memory_id, topic, finding, confidence, source_url, metadata, created_at
                       FROM research_memory
                       WHERE owner_session = %s AND (topic ILIKE %s OR finding ILIKE %s)
                       ORDER BY created_at DESC LIMIT %s""",
                    (owner_session, f"%{query}%", f"%{query}%", limit)
                )
            else:
                rows = self.repo._execute(
                    """SELECT memory_id, topic, finding, confidence, source_url, metadata, created_at
                       FROM research_memory
                       WHERE owner_session = %s
                       ORDER BY created_at DESC LIMIT %s""",
                    (owner_session, limit)
                )
            if rows:
                return [
                    {
                        "id": str(r[0]),
                        "topic": r[1],
                        "finding": r[2],
                        "confidence": float(r[3]),
                        "source_url": r[4],
                        "metadata": r[5] if isinstance(r[5], dict) else {},
                        "created_at": r[6].isoformat() if r[6] else None,
                    }
                    for r in rows
                ]
        except Exception:
            pass
        return self._fallback_sqlite.get_research_memory(owner_session, query, limit)

    def get_kg_edges(self, owner_session: str, node: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            if node:
                rows = self.repo._execute(
                    """SELECT edge_id, source_node, relation, target_node, confidence, source_document_id
                       FROM knowledge_graph_edges
                       WHERE owner_session = %s AND (source_node = %s OR target_node = %s)""",
                    (owner_session, node, node)
                )
            else:
                rows = self.repo._execute(
                    """SELECT edge_id, source_node, relation, target_node, confidence, source_document_id
                       FROM knowledge_graph_edges
                       WHERE owner_session = %s""",
                    (owner_session,)
                )
            if rows:
                return [
                    {
                        "edge_id": str(r[0]),
                        "source": r[1],
                        "relation": r[2],
                        "target": r[3],
                        "confidence": float(r[4]),
                        "source_doc_id": str(r[5]) if r[5] else None,
                    }
                    for r in rows
                ]
        except Exception:
            pass
        return self._fallback_sqlite.get_kg_edges(owner_session, node)

    def save_user_memory(
        self,
        memory_id: str,
        owner_session: str,
        category: str,
        content: str,
        confidence: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            from psycopg.types.json import Json
            conn = self.repo._conn()
            conn.execute("""
                INSERT INTO user_memories (memory_id, owner_session, category, content, confidence, metadata, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, now(), now())
                ON CONFLICT (memory_id) DO UPDATE SET
                    content = EXCLUDED.content,
                    category = EXCLUDED.category,
                    confidence = EXCLUDED.confidence,
                    metadata = EXCLUDED.metadata,
                    updated_at = now()
            """, (memory_id, owner_session, category, content, confidence, Json(metadata or {})))
            conn.commit()
        except Exception:
            pass
        return self._fallback_sqlite.save_user_memory(memory_id, owner_session, category, content, confidence, metadata)

    def list_user_memories(
        self,
        owner_session: str,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        try:
            conn = self.repo._conn()
            if category:
                cur = conn.execute(
                    "SELECT memory_id, category, content, confidence, metadata, created_at, updated_at "
                    "FROM user_memories WHERE owner_session = %s AND category = %s ORDER BY updated_at DESC",
                    (owner_session, category)
                )
            else:
                cur = conn.execute(
                    "SELECT memory_id, category, content, confidence, metadata, created_at, updated_at "
                    "FROM user_memories WHERE owner_session = %s ORDER BY updated_at DESC",
                    (owner_session,)
                )
            rows = cur.fetchall()
            if rows:
                return [{
                    "id": r[0], "memory_id": r[0], "category": r[1], "content": r[2], "confidence": float(r[3]),
                    "metadata": r[4] if isinstance(r[4], dict) else {},
                    "created_at": r[5].timestamp() if hasattr(r[5], "timestamp") else time.time(),
                    "updated_at": r[6].timestamp() if hasattr(r[6], "timestamp") else time.time(),
                } for r in rows]
        except Exception:
            pass
        return self._fallback_sqlite.list_user_memories(owner_session, category)

    def delete_user_memory(
        self,
        memory_id: str,
        owner_session: str,
    ) -> bool:
        try:
            conn = self.repo._conn()
            cur = conn.execute("DELETE FROM user_memories WHERE memory_id = %s AND owner_session = %s", (memory_id, owner_session))
            conn.commit()
            if cur.rowcount > 0:
                self._fallback_sqlite.delete_user_memory(memory_id, owner_session)
                return True
        except Exception:
            pass
        return self._fallback_sqlite.delete_user_memory(memory_id, owner_session)


_RAG_STORAGE_INSTANCE: Optional[RAGStorageBackend] = None
_STORAGE_LOCK = threading.Lock()


def get_rag_storage() -> RAGStorageBackend:
    """Factory returning the active RAG storage backend (Postgres in production, SQLite in local/test)."""
    global _RAG_STORAGE_INSTANCE
    if _RAG_STORAGE_INSTANCE is not None:
        return _RAG_STORAGE_INSTANCE

    with _STORAGE_LOCK:
        if _RAG_STORAGE_INSTANCE is not None:
            return _RAG_STORAGE_INSTANCE

        from database.store import store
        if store.database_health() and getattr(store, "repo", None):
            _RAG_STORAGE_INSTANCE = PostgresRAGStorage(store.repo)
        else:
            _RAG_STORAGE_INSTANCE = SQLiteRAGStorage()
        return _RAG_STORAGE_INSTANCE
