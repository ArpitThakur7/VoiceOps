"""Persistent local disk-backed hybrid RAG store (LanceDB + Tantivy BM25 + Multilingual E5)."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from threading import Lock
import time
from typing import Any

from voiceops.config import ROOT

RAG_TABLE = "knowledge_chunks"
DEFAULT_RAG_DIR = ROOT / "runtime" / "rag" / "lancedb"
SUPPORTED_MODES = ("hybrid", "vector", "fts")

_HINGLISH_FTS_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"वाशिंग\s*मशीन|वॉशिंग\s*मशीन|\bwashing\s*machine\b", re.I), "washer washing machine"),
    (re.compile(r"डिशवॉशर|डिशवाशर|दिशवॉशर|\bdishwasher\b", re.I), "dishwasher"),
    (re.compile(r"फ्रिज|फ़्रिज|रेफ्रिजरेटर|\bfridge\b", re.I), "refrigerator fridge cooling"),
    (re.compile(r"माइक्रोवेव|\bmicrowave\b", re.I), "microwave turntable"),
    (re.compile(r"अवन|ओवन|\boven\b", re.I), "oven stove"),
    (re.compile(r"ड्रायर|द्रायर|\bdryer\b", re.I), "dryer"),
    (re.compile(r"स्पिन|घूम\s*नहीं|चक्कर|\bspin\b", re.I), "spin drum belt"),
    (re.compile(r"पानी|ड्रेन|लीक|टपक|\bleak(?:ing)?\b|\bdrain(?:ing)?\b", re.I), "drain pump water leak hose"),
    (re.compile(r"आवाज़|आवाज|शोर|\b(?:noise|noisy|loud|sound|awaz)\b", re.I), "noise vibration fan rattle"),
    (re.compile(r"ठंडा|कूलिंग|\bthanda\b|\bcool(?:ing)?\b", re.I), "cooling compressor thermostat"),
    (re.compile(r"गरम|हीट|\bheat(?:ing)?\b", re.I), "heating element thermal fuse"),
    (re.compile(r"दरवाजा|डोर|लॉक|\block(?:ed)?\b|\bdoor\b", re.I), "door latch lock switch"),
    (re.compile(r"ऑन\s*नहीं|चालू\s*नहीं|पावर|\bpower\b|\bwon.?t\s*start\b", re.I), "power board fuse switch"),
)

_SAFE_FILTER_RE = re.compile(r"^[\w .,&/+\-()]{1,120}$")


@dataclass(frozen=True)
class RAGChunk:
    chunk_id: str
    doc_id: str
    source: str
    category: str
    model: str
    title: str
    section: str
    language: str
    url: str
    text: str
    steps: tuple[str, ...]
    tools: tuple[str, ...]
    okf_path: str = ""
    okf_sha256: str = ""
    okf_doc_type: str = "okf_repair_guide"

    def to_row(self, vector: list[float]) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "source": self.source,
            "category": self.category,
            "model": self.model,
            "title": self.title,
            "section": self.section,
            "language": self.language,
            "url": self.url,
            "text": self.text,
            "steps_json": json.dumps(list(self.steps), ensure_ascii=False),
            "tools_json": json.dumps(list(self.tools), ensure_ascii=False),
            "okf_path": self.okf_path,
            "okf_sha256": self.okf_sha256,
            "okf_doc_type": self.okf_doc_type,
            "vector": vector,
        }


def rag_root() -> Path:
    configured = os.environ.get("VOICEOPS_RAG_DIR", "").strip()
    return Path(configured) if configured else DEFAULT_RAG_DIR


def _clean_text(text: str) -> str:
    return " ".join(str(text or "").split())


def fts_query_text(query: str) -> str:
    """Enrich caller queries with English keyword hints for Tantivy BM25 matching."""
    base = _clean_text(query)
    if not base:
        return ""
    extras = [hint for pattern, hint in _HINGLISH_FTS_HINTS if pattern.search(base)]
    # Keep alphanumeric ASCII & Unicode word tokens cleanly without Tantivy syntax chars.
    safe_base = re.sub(r"[^\w\u0900-\u097F\s-]", " ", base)
    return _clean_text(f"{safe_base} {' '.join(extras)}")


def chunk_guide(
    *,
    doc_id: str,
    source: str,
    category: str,
    model: str,
    title: str,
    steps: list[str] | tuple[str, ...],
    tools: list[str] | tuple[str, ...] = (),
    url: str = "",
    language: str = "en",
    steps_per_chunk: int = 3,
    max_chars: int = 620,
    okf_path: str = "",
    okf_sha256: str = "",
    okf_doc_type: str = "okf_repair_guide",
) -> list[RAGChunk]:
    """Split a repair guide or document into bounded searchable chunks preserving guide context."""
    clean_title = _clean_text(title)
    clean_model = _clean_text(model) or clean_title
    clean_category = _clean_text(category) or "Appliance"
    clean_tools = tuple(dict.fromkeys(_clean_text(t) for t in tools if _clean_text(t)))[:8]
    clean_steps = [_clean_text(s) for s in steps if _clean_text(s)]
    if not clean_steps:
        return []

    tool_line = f"Tools: {', '.join(clean_tools)}. " if clean_tools else ""
    chunks: list[RAGChunk] = []
    idx = 0
    chunk_num = 1
    while idx < len(clean_steps):
        picked: list[str] = []
        chars = 0
        while idx < len(clean_steps) and len(picked) < max(1, steps_per_chunk):
            candidate = clean_steps[idx]
            if picked and chars + len(candidate) > max_chars:
                break
            picked.append(candidate)
            chars += len(candidate)
            idx += 1
        start_step = idx - len(picked) + 1
        end_step = idx
        section = (
            clean_title
            if len(clean_steps) <= steps_per_chunk
            else f"Steps {start_step}–{end_step}"
        )
        body = " ".join(picked)
        header = f"{clean_category} | {clean_model} | {clean_title} | {section}. {tool_line}"
        full_text = _clean_text(f"{header}{body}")
        digest = sha256(f"{doc_id}:{chunk_num}:{full_text}".encode("utf-8")).hexdigest()[:24]
        chunks.append(
            RAGChunk(
                chunk_id=digest,
                doc_id=doc_id,
                source=source,
                category=clean_category,
                model=clean_model,
                title=clean_title,
                section=section,
                language=language,
                url=url,
                text=full_text,
                steps=tuple(picked),
                tools=clean_tools,
                okf_path=okf_path,
                okf_sha256=okf_sha256,
                okf_doc_type=okf_doc_type,
            )
        )
        chunk_num += 1
    return chunks


def chunk_okf_documents(documents: dict[str, Any]) -> list[RAGChunk]:
    """Chunk validated OKF documents into LanceDB rows carrying OKF paths and SHA-256 checksums."""
    from voiceops.rag_okf import extract_okf_rag_steps

    chunks: list[RAGChunk] = []
    for rel, doc in sorted(documents.items()):
        if doc.doc_type in {"okf_index", "okf_log", "okf_category"}:
            continue
        meta = doc.metadata or {}
        steps = extract_okf_rag_steps(doc)
        if not steps:
            continue
        is_core = rel.startswith("core/")
        model = str(meta.get("model") or meta.get("model_id") or doc.title)
        raw_appliance = str(meta.get("appliance") or "").strip()
        category = str(
            meta.get("category")
            or (raw_appliance.title() if raw_appliance else ("OKF Service Policy" if doc.doc_type == "service_policy" else "OKF Manuals"))
        )
        source = str(meta.get("source") or ("okf" if is_core else "okf-vault"))
        tools = list(meta.get("tools") or doc.tags[:5])
        doc_id = str(meta.get("doc_id") or f"okf:{rel}")
        chunks.extend(
            chunk_guide(
                doc_id=doc_id,
                source=source,
                category=category,
                model=model,
                title=doc.title,
                steps=steps,
                tools=tools,
                url=str(meta.get("url") or ""),
                language=str(meta.get("language") or "en"),
                steps_per_chunk=4 if is_core else 3,
                max_chars=580,
                okf_path=doc.path,
                okf_sha256=doc.sha256,
                okf_doc_type=doc.doc_type,
            )
        )
    return chunks


def _filter_expression(*, category: str | None = None, source: str | None = None) -> str | None:
    clauses = []
    for col, raw in (("category", category), ("source", source)):
        if not raw:
            continue
        cleaned = _clean_text(raw)
        if not cleaned or cleaned.lower() == "all":
            continue
        if not _SAFE_FILTER_RE.fullmatch(cleaned):
            raise ValueError(f"Unsupported {col} filter value.")
        escaped = cleaned.replace("'", "''")
        clauses.append(f"{col} = '{escaped}'")
    return " AND ".join(clauses) if clauses else None


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
    return round(total / (1024 * 1024), 2)


def _format_hit(row: dict[str, Any], *, mode: str) -> dict[str, Any]:
    raw_steps = row.get("steps_json") or "[]"
    raw_tools = row.get("tools_json") or "[]"
    try:
        steps = json.loads(raw_steps) if isinstance(raw_steps, str) else list(raw_steps)
    except ValueError:
        steps = []
    try:
        tools = json.loads(raw_tools) if isinstance(raw_tools, str) else list(raw_tools)
    except ValueError:
        tools = []

    if "_relevance_score" in row and row["_relevance_score"] is not None:
        raw_rrf = float(row["_relevance_score"])
        score = min(1.0, raw_rrf / (2.0 / 61.0)) if mode == "hybrid" and raw_rrf <= 0.1 else raw_rrf
    elif "_score" in row and row["_score"] is not None:
        raw_bm25 = float(row["_score"])
        score = raw_bm25 / (raw_bm25 + 6.0) if raw_bm25 > 0 else 0.0
    elif "_distance" in row and row["_distance"] is not None:
        score = max(0.0, min(1.0, 1.0 - float(row["_distance"])))
    else:
        score = 0.0

    return {
        "chunk_id": row["chunk_id"],
        "doc_id": row["doc_id"],
        "source": row["source"],
        "category": row["category"],
        "model": row["model"],
        "title": row["title"],
        "section": row["section"],
        "language": row["language"],
        "url": row.get("url") or "",
        "text": row["text"],
        "steps": steps,
        "tools": tools,
        "okf_path": row.get("okf_path") or "",
        "okf_sha256": row.get("okf_sha256") or "",
        "okf_doc_type": row.get("okf_doc_type") or "okf_repair_guide",
        "score": round(score, 4),
        "mode": mode,
    }


class LanceRAGStore:
    """Disk-persisted LanceDB vector + Tantivy BM25 hybrid retrieval engine."""

    def __init__(self, db_dir: Path | str | None = None, encoder=None):
        self.db_dir = Path(db_dir) if db_dir is not None else rag_root()
        self.stats_path = self.db_dir.parent / "stats.json"
        self._encoder = encoder
        self._lock = Lock()
        self._db = None
        self._table = None

    def _get_encoder(self):
        if self._encoder is None:
            from voiceops.manual_semantic import load_best_semantic_encoder

            encoder, _ = load_best_semantic_encoder()
            if encoder is None:
                raise RuntimeError("Install multilingual-e5-small via scripts/setup_manual_encoder.py.")
            self._encoder = encoder
        return self._encoder

    def _open_table(self):
        import lancedb

        with self._lock:
            if self._db is None:
                if not self.db_dir.exists():
                    return None
                self._db = lancedb.connect(str(self.db_dir))
            if self._table is None:
                names = set(self._db.list_tables().tables) if hasattr(self._db, "list_tables") else set(self._db.table_names())
                if RAG_TABLE not in names:
                    return None
                self._table = self._db.open_table(RAG_TABLE)
            return self._table

    def is_ready(self) -> bool:
        try:
            table = self._open_table()
            return table is not None and table.count_rows() > 0
        except Exception:
            return False

    def ingest_chunks(
        self,
        chunks: list[RAGChunk],
        *,
        replace: bool = True,
        batch_size: int = 64,
        commit_batch: int = 2048,
        build_vector_index: bool = True,
        extra_stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        import lancedb
        from lancedb.index import FTS

        if not chunks:
            raise ValueError("Cannot ingest an empty chunk list.")
        encoder = self._get_encoder()
        encode_fn = getattr(encoder, "encode_passages", None) or encoder.encode

        self.db_dir.mkdir(parents=True, exist_ok=True)
        db = lancedb.connect(str(self.db_dir))

        table = None
        pending_rows: list[dict[str, Any]] = []
        categories: dict[str, int] = {}
        sources: dict[str, int] = {}
        doc_ids: set[str] = set()

        def flush():
            nonlocal table
            if not pending_rows:
                return
            if table is None and replace:
                table = db.create_table(RAG_TABLE, pending_rows, mode="overwrite")
            elif table is None:
                names = set(db.list_tables().tables) if hasattr(db, "list_tables") else set(db.table_names())
                if RAG_TABLE in names:
                    table = db.open_table(RAG_TABLE)
                    table.add(pending_rows)
                else:
                    table = db.create_table(RAG_TABLE, pending_rows)
            else:
                table.add(pending_rows)
            pending_rows.clear()

        t_start = time.perf_counter()
        total_chunks_in = len(chunks)
        for offset in range(0, total_chunks_in, batch_size):
            batch = chunks[offset:offset + batch_size]
            vectors = encode_fn([chunk.text for chunk in batch])
            for chunk, vec in zip(batch, vectors):
                pending_rows.append(chunk.to_row([float(x) for x in vec.tolist()]))
                categories[chunk.category] = categories.get(chunk.category, 0) + 1
                sources[chunk.source] = sources.get(chunk.source, 0) + 1
                doc_ids.add(chunk.doc_id)
            if len(pending_rows) >= commit_batch:
                flush()
                done = min(offset + batch_size, total_chunks_in)
                print(f"Embedded {done}/{total_chunks_in} OKF chunks...", flush=True)
        flush()

        assert table is not None
        if hasattr(table, "optimize"):
            table.optimize()
        table.create_index("text", config=FTS(), replace=True)
        total_rows = int(table.count_rows())
        vector_index_type = "flat-cosine"
        if build_vector_index and total_rows >= 512:
            table.create_index(
                metric="cosine",
                vector_column_name="vector",
                index_type="IVF_HNSW_SQ",
                num_partitions=min(64, max(8, int(total_rows ** 0.5))),
                replace=True,
            )
            vector_index_type = "IVF_HNSW_SQ(cosine)"

        with self._lock:
            self._db = db
            self._table = table

        elapsed_s = round(time.perf_counter() - t_start, 2)
        summary = {
            "ready": True,
            "engine": "lancedb",
            "table": RAG_TABLE,
            "vector_index": vector_index_type,
            "fts_index": "tantivy-bm25",
            "encoder": "multilingual-e5-small",
            "dimension": 384,
            "total_chunks": total_rows,
            "total_docs": len(doc_ids),
            "okf_verified": any(chunk.okf_sha256 for chunk in chunks[:10]),
            "categories": dict(sorted(categories.items(), key=lambda kv: (-kv[1], kv[0]))),
            "sources": dict(sorted(sources.items(), key=lambda kv: (-kv[1], kv[0]))),
            "disk_mb": _dir_size_mb(self.db_dir),
            "ingest_seconds": elapsed_s,
            **(extra_stats or {}),
        }
        self.stats_path.parent.mkdir(parents=True, exist_ok=True)
        self.stats_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary

    def stats(self) -> dict[str, Any]:
        if self.stats_path.is_file():
            try:
                data = json.loads(self.stats_path.read_text(encoding="utf-8"))
                if self.db_dir.exists():
                    data["ready"] = True
                    return data
            except ValueError:
                pass
        table = self._open_table()
        if table is None:
            return {
                "ready": False,
                "engine": "lancedb",
                "total_chunks": 0,
                "total_docs": 0,
                "categories": {},
                "sources": {},
                "disk_mb": 0.0,
            }
        total = int(table.count_rows())
        return {
            "ready": total > 0,
            "engine": "lancedb",
            "table": RAG_TABLE,
            "total_chunks": total,
            "total_docs": 0,
            "categories": {},
            "sources": {},
            "disk_mb": _dir_size_mb(self.db_dir),
        }

    def search(
        self,
        query: str,
        *,
        category: str | None = None,
        source: str | None = None,
        mode: str = "hybrid",
        limit: int = 8,
    ) -> dict[str, Any]:
        cleaned = _clean_text(query)
        mode_norm = mode if mode in SUPPORTED_MODES else "hybrid"
        bounded_limit = max(1, min(int(limit), 25))
        if not cleaned:
            return {"hits": [], "latency_ms": 0.0, "mode": mode_norm, "total_matches": 0}

        table = self._open_table()
        if table is None:
            return {"hits": [], "latency_ms": 0.0, "mode": mode_norm, "total_matches": 0}

        where = _filter_expression(category=category, source=source)
        fts_text = fts_query_text(cleaned)
        t0 = time.perf_counter()

        if mode_norm == "fts":
            if not fts_text:
                return {"hits": [], "latency_ms": 0.0, "mode": "fts", "total_matches": 0}
            builder = table.search(fts_text, query_type="fts")
        elif mode_norm == "vector":
            encode_q = getattr(self._get_encoder(), "encode_queries", None) or self._get_encoder().encode
            qv = encode_q([cleaned])[0].tolist()
            builder = table.search(qv, query_type="vector")
        else:
            from lancedb.rerankers import RRFReranker

            encode_q = getattr(self._get_encoder(), "encode_queries", None) or self._get_encoder().encode
            qv = encode_q([cleaned])[0].tolist()
            if fts_text:
                builder = (
                    table.search(query_type="hybrid")
                    .vector(qv)
                    .text(fts_text)
                    .rerank(RRFReranker())
                )
            else:
                builder = table.search(qv, query_type="vector")
                mode_norm = "vector"

        if where:
            builder = builder.where(where)
        rows = builder.limit(bounded_limit).to_list()
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        hits = [_format_hit(row, mode=mode_norm) for row in rows]
        return {
            "hits": hits,
            "latency_ms": latency_ms,
            "mode": mode_norm,
            "total_matches": len(hits),
        }


_RAG_LOCK = Lock()
_RAG_CACHE: dict[Path, LanceRAGStore] = {}


def live_rag_store(db_dir: Path | str | None = None) -> LanceRAGStore | None:
    """Return the active persistent LanceDB RAG store if initialized on disk, else None."""
    if os.environ.get("VOICEOPS_RAG_ENABLED", "1").strip().lower() in {"0", "false", "no"}:
        return None
    target = Path(db_dir) if db_dir is not None else rag_root()
    if not target.exists():
        return None
    try:
        import lancedb  # noqa: F401
    except ImportError:
        return None
    with _RAG_LOCK:
        store = _RAG_CACHE.get(target)
        if store is None:
            store = LanceRAGStore(target)
            _RAG_CACHE[target] = store
        return store if store.is_ready() else None
