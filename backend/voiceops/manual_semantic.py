"""Offline CPU semantic & multilingual hybrid challengers for manual retrieval."""
from threading import Lock

import numpy as np

from voiceops.config import MODELS
from voiceops.manuals import extract_code


class LocalMiniLM:
    def __init__(
        self,
        folder=MODELS / "manual-minilm",
        *,
        model_relpath="onnx/model.onnx",
        query_prefix: str = "",
        passage_prefix: str = "",
    ):
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        model = folder / model_relpath
        if not model.is_file() or not (folder / "tokenizer.json").is_file():
            raise FileNotFoundError("Install the optional encoder with scripts/setup_manual_encoder.py")
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}

    def encode(self, texts, *, prefix: str = ""):
        if prefix:
            texts = [prefix + t for t in texts]
        tokens = self.tokenizer.encode_batch(texts)
        values = {
            "input_ids": np.asarray([token.ids for token in tokens], dtype=np.int64),
            "attention_mask": np.asarray([token.attention_mask for token in tokens], dtype=np.int64),
            "token_type_ids": np.asarray([token.type_ids for token in tokens], dtype=np.int64),
        }
        hidden = self.session.run(None, {k: v for k, v in values.items() if k in self.inputs})[0]
        mask = values["attention_mask"][..., None]
        pooled = (hidden * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1)
        return (pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)).astype(np.float32)

    def encode_queries(self, queries):
        return self.encode(queries, prefix=self.query_prefix)

    def encode_passages(self, passages):
        return self.encode(passages, prefix=self.passage_prefix)


class MultilingualE5Encoder(LocalMiniLM):
    def __init__(self, folder=MODELS / "manual-multilingual-e5"):
        super().__init__(
            folder,
            model_relpath="onnx/model_quantized.onnx",
            query_prefix="query: ",
            passage_prefix="passage: ",
        )


_ENCODER_LOCK = Lock()
_ENCODER_CACHE: dict[str, tuple[LocalMiniLM, float]] = {}


def load_best_semantic_encoder():
    e5_dir = MODELS / "manual-multilingual-e5"
    if (e5_dir / "onnx" / "model_quantized.onnx").is_file() and (e5_dir / "tokenizer.json").is_file():
        with _ENCODER_LOCK:
            if "multilingual-e5" not in _ENCODER_CACHE:
                _ENCODER_CACHE["multilingual-e5"] = (MultilingualE5Encoder(e5_dir), 0.82)
            return _ENCODER_CACHE["multilingual-e5"]
    minilm_dir = MODELS / "manual-minilm"
    if (minilm_dir / "onnx" / "model.onnx").is_file() and (minilm_dir / "tokenizer.json").is_file():
        with _ENCODER_LOCK:
            if "minilm" not in _ENCODER_CACHE:
                _ENCODER_CACHE["minilm"] = (LocalMiniLM(minilm_dir), 0.35)
            return _ENCODER_CACHE["minilm"]
    return None, None


class HybridManualLibrary:
    """Drop-in ManualLibrary proxy adding multilingual ONNX + RRF hybrid search."""

    def __init__(self, library, encoder, min_similarity: float):
        self._library = library
        self._hybrid = HybridManualSearch(library, encoder, min_similarity)

    def warm(self):
        self._hybrid.warm()

    def search_manual(self, model_id, question, error_code=None):
        return self._hybrid.search_manual(model_id, question, error_code)

    def __getattr__(self, name):
        return getattr(self._library, name)


def live_manual_library(connect):
    import os
    from voiceops.manuals import ManualLibrary

    base = ManualLibrary(connect)
    if os.environ.get("VOICEOPS_HYBRID_MANUALS", "1").strip().lower() in {"0", "false", "no"}:
        return base
    encoder, threshold = load_best_semantic_encoder()
    if encoder is None:
        return base
    return HybridManualLibrary(base, encoder, threshold)


def fused_ranks(lexical_ids, semantic_ids):
    scores = {}
    for ranking in (lexical_ids, semantic_ids):
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


class HybridManualSearch:
    """Cache immutable passage embeddings; fetch the active revision for every query."""
    def __init__(self, library, encoder, min_similarity=0.80):
        self.library = library
        self.encoder = encoder
        self.min_similarity = min_similarity
        self._cache = {}
        self._lock = Lock()

    def _passage_text(self, row):
        base = f"{row['section']}. {row['text']}"
        if hasattr(self.library, "step_translations"):
            tr = self.library.step_translations(row["passage_id"])
            if tr:
                base = f"{base} {' '.join(tr.values())}"
        return base

    def _index(self, rows):
        key = tuple(row["passage_id"] for row in rows)
        with self._lock:
            if key not in self._cache:
                vectors = []
                encode_fn = getattr(self.encoder, "encode_passages", None) or self.encoder.encode
                for start in range(0, len(rows), 16):
                    batch = rows[start:start + 16]
                    vectors.append(encode_fn([self._passage_text(row) for row in batch]))
                model = rows[0]["model_id"]
                self._cache = {k: v for k, v in self._cache.items() if v[0] != model}
                self._cache[key] = (model, np.vstack(vectors))
            return self._cache[key][1]

    def warm(self):
        for model in self.library.models():
            rows = self.library.active_passages(model)
            if rows:
                self._index(rows)

    def search_manual(self, model_id, question, error_code=None):
        lexical = self.library.search_manual(model_id, question, error_code)
        if lexical["status"] == "clarify" or error_code or extract_code(question) or not question.strip():
            return lexical
        # Preserve unambiguous single-passage FTS matches instead of diluting them into multi-choice prompts.
        if lexical["status"] == "found" and len(lexical["sources"]) == 1:
            return lexical
        rows = self.library.active_passages(model_id)
        if not rows:
            return lexical
        vectors = self._index(rows)
        encode_q = getattr(self.encoder, "encode_queries", None) or self.encoder.encode
        scores = vectors @ encode_q([question])[0]
        semantic = [rows[i]["passage_id"] for i in np.argsort(-scores, kind="stable")
                    if scores[i] >= self.min_similarity][:3]
        active = {row["passage_id"]: row for row in rows}
        lexical_ids = [row["passage_id"] for row in lexical["sources"] if row["passage_id"] in active]
        ranked = fused_ranks(lexical_ids, semantic)[:3]
        return {"status": "found" if ranked else "unsupported", "sources": [active[k] for k in ranked]}
