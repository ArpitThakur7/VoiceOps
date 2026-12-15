import json

import pytest

from voiceops.manuals import DEMO_MANUALS, ManualLibrary


def test_approval_is_idempotent_and_preserves_the_original_citation(store):
    library = ManualLibrary(store.connect)
    model = "Aster D100"
    original = library.search_manual(model, "E24")["sources"][0]
    pdf = (DEMO_MANUALS / "aster-d100.pdf").read_bytes()
    passages = json.loads((DEMO_MANUALS / "aster-d100.json").read_text())["passages"]
    # A second edition can review different excerpts of the same underlying pages.
    for _ in range(2):
        assert library.stage_pdf(model, "second review", pdf)["state"] == "draft"
    assert library.search_manual(model, "E24")["sources"][0] == original
    with pytest.raises(ValueError):
        library.approve(model, "second review", [{**passages[0], "steps": ["unapproved instruction"]}])
    for _ in range(2):
        library.approve(model, "second review", passages)
    fresh = library.search_manual(model, "E24")["sources"][0]
    assert fresh["revision"] == "second review" and fresh["passage_id"] != original["passage_id"]
    assert library.passage(original["passage_id"]) == original
    assert library.pdf(original["passage_id"]) == (DEMO_MANUALS / "revisions/aster-d100-1.1.pdf").read_bytes()
    assert library.pdf(fresh["passage_id"]) == pdf


def test_shared_code_requires_one_known_model(store):
    library = ManualLibrary(store.connect)
    assert library.search_manual(None, "E24") == {"status": "clarify", "sources": []}
    for model, section in [("Aster D100", "Delay start"), ("Aster D200", "Rinse aid reminder")]:
        assert library.search_manual(model, "E twenty four")["sources"][0]["section"] == section
        assert library.search_manual(model, "E99") == {"status": "unsupported", "sources": []}


def test_hybrid_manual_library_proxy_and_revision_cache(store):
    import numpy as np
    from voiceops.manual_semantic import HybridManualLibrary

    class FakeEncoder:
        def __init__(self):
            self.passage_calls = 0

        def encode_passages(self, texts):
            self.passage_calls += 1
            rows = []
            for text in texts:
                if "quiet" in text.lower():
                    rows.append([1.0, 0.0])
                elif "timer display" in text.lower():
                    rows.append([0.0, 1.0])
                else:
                    rows.append([0.0, 0.0])
            return np.asarray(rows, dtype=np.float32)

        def encode_queries(self, texts):
            rows = [[1.0, 0.0] if "awaz" in t.lower() or "noise" in t.lower() else [0.0, 1.0] for t in texts]
            return np.asarray(rows, dtype=np.float32)

    base = ManualLibrary(store.connect)
    encoder = FakeEncoder()
    hybrid = HybridManualLibrary(base, encoder, min_similarity=0.80)
    assert hybrid.models() == base.models()
    found = hybrid.search_manual("Aster D100", "awaz kam kaise kare")
    assert found["status"] == "found"
    assert found["sources"][0]["section"] == "Quiet mode"
    assert encoder.passage_calls == 1
    hybrid.search_manual("Aster D100", "reduce noise")
    assert encoder.passage_calls == 1
    assert hybrid.search_manual(None, "E11")["status"] == "clarify"


def test_live_multilingual_e5_retrieves_hindi_paraphrase(store):
    from voiceops.config import MODELS
    from voiceops.manual_semantic import live_manual_library

    if not (MODELS / "manual-multilingual-e5/onnx/model_quantized.onnx").is_file():
        pytest.skip("Optional multilingual-e5 model not downloaded.")
    hybrid = live_manual_library(store.connect)
    res = hybrid.search_manual("Aster D100", "मशीन चलते समय आवाज़ कम कैसे करें?")
    assert res["status"] == "found"
    assert any(src["section"] == "Quiet mode" for src in res["sources"])


def test_resolve_models_blocks_devanagari_unknown_brand_and_allows_hindi_pronoun(store):
    library = ManualLibrary(store.connect)
    assert library.resolve_models("सैमसंग D100") == []
    assert library.resolve_models("मेरा D100") == ["Aster D100"]

