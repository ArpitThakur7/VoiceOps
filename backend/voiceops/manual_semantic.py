"""Offline CPU challenger for the model-scoped lexical manual lookup."""
from threading import Lock

import numpy as np

from voiceops.config import MODELS
from voiceops.manuals import extract_code


class LocalMiniLM:
    def __init__(self, folder=MODELS / "manual-minilm"):
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        model = folder / "onnx" / "model.onnx"
        if not model.is_file() or not (folder / "tokenizer.json").is_file():
            raise FileNotFoundError("Install the optional encoder with scripts/setup_manual_encoder.py")
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}

    def encode(self, texts):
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


def fused_ranks(lexical_ids, semantic_ids):
    scores = {}
    for ranking in (lexical_ids, semantic_ids):
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


class HybridManualSearch:
    """Cache immutable passage embeddings; fetch the active revision for every query."""
    def __init__(self, library, encoder, min_similarity):
        self.library = library
        self.encoder = encoder
        self.min_similarity = min_similarity
        self._cache = {}
        self._lock = Lock()

    def _index(self, rows):
        key = tuple(row["passage_id"] for row in rows)
        with self._lock:
            if key not in self._cache:
                vectors = []
                for start in range(0, len(rows), 16):
                    batch = rows[start:start + 16]
                    vectors.append(self.encoder.encode([f"{row['section']}. {row['text']}" for row in batch]))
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
        rows = self.library.active_passages(model_id)
        if not rows:
            return lexical
        vectors = self._index(rows)
        scores = vectors @ self.encoder.encode([question])[0]
        semantic = [rows[i]["passage_id"] for i in np.argsort(-scores, kind="stable")
                    if scores[i] >= self.min_similarity][:3]
        active = {row["passage_id"]: row for row in rows}
        lexical_ids = [row["passage_id"] for row in lexical["sources"] if row["passage_id"] in active]
        ranked = fused_ranks(lexical_ids, semantic)[:3]
        return {"status": "found" if ranked else "unsupported", "sources": [active[k] for k in ranked]}
