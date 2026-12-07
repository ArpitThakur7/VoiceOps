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
