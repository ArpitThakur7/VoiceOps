import json
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import pytest

from voiceops import server
from voiceops.dialogue import Dialogue
from voiceops.languages import hindi_reply
from voiceops.manuals import ManualLibrary
from voiceops.okf import OKF_ROOT, OKFError, load_bundle, sync_okf_bundle
from voiceops.workflow import BookingWorkflow


async def first_candidate(question, candidates):
    return candidates[0]["step_id"]


def test_okf_bundle_syncs_with_postgresql_and_api(store, monkeypatch):
    bundle = load_bundle(OKF_ROOT)
    assert len(bundle["documents"]) == 20
    assert len(bundle["manuals"]) == 2
    assert len(bundle["branches"]) == 3
    assert len(bundle["policies"]) == 1

    library = ManualLibrary(store.connect)
    assert library.model_appliance("Aster D100") == "dishwasher"
    assert library.model_appliance("Aster D200") == "dishwasher"
    docs = library.okf_documents()
    assert len(docs) == 20
    assert library.okf_document("index.md")["doc_type"] == "okf_index"

    monkeypatch.setattr("voiceops.manuals.ManualLibrary", lambda: library)
    with TestClient(server.app) as client:
        listing = client.get("/api/knowledge")
        assert listing.status_code == 200
        assert len(listing.json()["documents"]) == 20
        detail = client.get("/api/knowledge/policies/diagnostic-visit.md")
        assert detail.status_code == 200
        assert detail.json()["doc_type"] == "service_policy"
        assert client.get("/api/knowledge/missing.md").status_code == 404

        async def fake_llm():
            return False

        monkeypatch.setattr(server, "llm_ready", fake_llm)
        monkeypatch.setattr(server.database, "healthy", lambda: True)
        status_ok = client.get("/api/status").json()
        assert status_ok["okf_documents"] == 20
        assert isinstance(status_ok["multilingual_ready"], bool)
        monkeypatch.setattr(server.database, "healthy", lambda: False)
        status_down = client.get("/api/status").json()
        assert status_down["okf_documents"] == 0


def test_okf_rejects_broken_links_orphans_and_unverified_excerpts(tmp_path, store):
    bundle_dir = tmp_path / "knowledge"
    shutil.copytree(OKF_ROOT, bundle_dir)

    orphan = bundle_dir / "policies" / "unlinked.md"
    orphan.write_text(
        "---\ntype: note\ntitle: Orphan\ndescription: Unlinked\ntags: [test]\ntimestamp: 2026-12-11\n---\n\n# Orphan\n",
        encoding="utf-8",
    )
    with pytest.raises(OKFError, match="Unlinked OKF files"):
        load_bundle(bundle_dir)
    orphan.unlink()

    index_file = bundle_dir / "index.md"
    index_file.write_text(index_file.read_text(encoding="utf-8") + "\n- [Missing](missing.md)\n", encoding="utf-8")
    with pytest.raises(OKFError, match="broken OKF link"):
        load_bundle(bundle_dir)

    shutil.rmtree(bundle_dir)
    shutil.copytree(OKF_ROOT, bundle_dir)
    passage_file = bundle_dir / "appliances" / "aster-d200" / "quiet-mode.md"
    passage_file.write_text(
        passage_file.read_text(encoding="utf-8").replace(
            "Open Settings, select Sound, and choose Quiet.",
            "Unplug the machine and rewrite the control board.",
        ),
        encoding="utf-8",
    )
    with store.connect() as conn:
        with pytest.raises(ValueError, match="contiguous passage"):
            sync_okf_bundle(conn, bundle_dir)


@pytest.mark.asyncio
async def test_okf_drives_new_appliance_branch_and_hindi_step_without_python_edits(tmp_path, store):
    import sys
    scripts_dir = str(Path(__file__).resolve().parents[1] / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from build_demo_manuals import render_pdf

    pdf_path = tmp_path / "boreal-w300.pdf"
    passages = [
        {
            "page": 2, "section": "Drain filter", "error_code": "F08",
            "text": "F08 indicates a blocked drain filter. Turn off power and open the lower service flap.",
            "steps": ["Turn off power and open the lower service flap."],
        },
        {
            "page": 3, "section": "Door seal", "error_code": None,
            "text": "Wipe the rubber door seal with a damp cloth before closing the latch.",
            "steps": ["Wipe the rubber door seal with a damp cloth before closing the latch."],
        },
    ]
    pdf_path.write_bytes(render_pdf("Boreal W300", "1.0", passages))

    bundle_dir = tmp_path / "okf"
    (bundle_dir / "appliances" / "boreal-w300").mkdir(parents=True)
    (bundle_dir / "index.md").write_text(
        "---\ntype: okf_index\ntitle: Custom Bundle\ndescription: Custom test OKF\ntags: [test]\ntimestamp: 2026-12-11\n---\n\n"
        "- [Log](log.md)\n- [Boreal W300](appliances/boreal-w300/index.md)\n",
        encoding="utf-8",
    )
    (bundle_dir / "log.md").write_text(
        "---\ntype: okf_log\ntitle: Log\ndescription: Test log\ntags: [log]\ntimestamp: 2026-12-11\n---\n\n# Log\n",
        encoding="utf-8",
    )
    (bundle_dir / "appliances" / "boreal-w300" / "index.md").write_text(
        f"---\ntype: appliance_manual\nmodel_id: Boreal W300\nappliance: washing machine\nrevision: '1.0'\n"
        f"pdf: {pdf_path.relative_to(tmp_path).as_posix()}\ntitle: Boreal W300\n"
        f"description: Test washer manual\ntags: [washer]\ntimestamp: 2026-12-11\n---\n\n"
        "- [Drain](drain-filter.md)\n- [Seal](door-seal.md)\n- [Door branch](branch-door.md)\n",
        encoding="utf-8",
    )
    (bundle_dir / "appliances" / "boreal-w300" / "drain-filter.md").write_text(
        "---\ntype: manual_passage\nmodel_id: Boreal W300\nappliance: washing machine\nrevision: '1.0'\n"
        "page: 2\nsection: Drain filter\nerror_code: F08\ntitle: Drain filter\ndescription: F08\ntags: [f08]\ntimestamp: 2026-12-11\n---\n\n"
        "## Verified Passage\n\n> F08 indicates a blocked drain filter. Turn off power and open the lower service flap.\n\n"
        "## Spoken Steps\n\n1. Turn off power and open the lower service flap.\n\n"
        "## Localized Steps (hi)\n\n1. बिजली बंद करके निचला सर्विस फ्लैप खोलें।\n",
        encoding="utf-8",
    )
    (bundle_dir / "appliances" / "boreal-w300" / "door-seal.md").write_text(
        "---\ntype: manual_passage\nmodel_id: Boreal W300\nappliance: washing machine\nrevision: '1.0'\n"
        "page: 3\nsection: Door seal\nerror_code: null\ntitle: Door seal\ndescription: Seal\ntags: [door]\ntimestamp: 2026-12-11\n---\n\n"
        "## Verified Passage\n\n> Wipe the rubber door seal with a damp cloth before closing the latch.\n\n"
        "## Spoken Steps\n\n1. Wipe the rubber door seal with a damp cloth before closing the latch.\n\n"
        "## Localized Steps (hi)\n\n1. कुंडी बंद करने से पहले रबर की डोर सील को गीले कपड़े से पोंछें।\n",
        encoding="utf-8",
    )
    (bundle_dir / "appliances" / "boreal-w300" / "branch-door.md").write_text(
        "---\ntype: troubleshooting_branch\nmodel_id: Boreal W300\nrevision: '1.0'\ntitle: Door check\n"
        "description: Clarify door issue\ntags: [door]\ntimestamp: 2026-12-11\n"
        "match_groups:\n  - [door, latch]\n  - [odd, tight, stuck]\nwhen_none: []\nexclude_if_error_code: true\n"
        "prompt: Is the rubber seal dirty, or is the latch loose?\n"
        "prompt_hi: क्या रबर की सील गंदी है या कुंडी ढीली है?\n"
        "choices:\n  - aliases: [seal, dirty, first]\n    target_section: Door seal\n"
        "  - aliases: [latch, loose, second]\n    target_section: null\n---\n\n# Door check\n",
        encoding="utf-8",
    )

    with store.connect() as conn:
        summary = sync_okf_bundle(conn, bundle_dir, project_root=tmp_path)
    assert summary["manuals"] == 1 and summary["branches"] == 1

    dialogue = Dialogue(lambda event: None, language="hi")
    flow = BookingWorkflow("okf-washer", dialogue, store)
    q = "My Boreal W300 door feels tight"
    rid = dialogue.begin_response(q)
    branch_prompt = await flow.support.reply(q, rid, first_candidate, flow.request_handoff)
    assert branch_prompt == "Is the rubber seal dirty, or is the latch loose?"
    assert flow.support.appliance == "washing machine"
    assert hindi_reply(branch_prompt, flow.support.step_translations) == "क्या रबर की सील गंदी है या कुंडी ढीली है?"

    rid = dialogue.begin_response("dirty seal")
    step_reply = await flow.support.reply("dirty seal", rid, first_candidate, flow.request_handoff)
    assert "Wipe the rubber door seal" in step_reply
    hi_step = hindi_reply(step_reply, flow.support.step_translations)
    assert "Boreal W300 के मैनुअल का पन्ना 3" in hi_step
    assert "रबर की डोर सील" in hi_step
