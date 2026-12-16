import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from voiceops import server
from voiceops.booking_agent import BookingLLM
from voiceops.dialogue import Dialogue
from voiceops.rag_okf import build_okf_manifest_index, compile_rag_okf_bundle, read_compiled_okf_document
from voiceops.rag_store import LanceRAGStore, _filter_expression, chunk_guide, chunk_okf_documents, fts_query_text
from voiceops.workflow import BookingWorkflow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from setup_rag_database import normalize_category  # noqa: E402


def test_chunk_guide_splits_steps_and_preserves_metadata():
    steps = [
        "Unplug the washing machine and remove two screws.",
        "Open the lower filter flap and drain standing water.",
        "Inspect the drain impeller for lint or coins.",
        "Clean the rubber door seal before closing the latch.",
    ]
    chunks = chunk_guide(
        doc_id="ifixit:101",
        source="ifixit-appliance",
        category="Washing Machine",
        model="Kenmore Elite HE3",
        title="Door Lock & Drain Filter Cleaning",
        steps=steps,
        tools=["Torx T20", "Towel"],
        url="https://www.ifixit.com/Guide/101",
        steps_per_chunk=2,
    )
    assert len(chunks) == 2
    assert chunks[0].section == "Steps 1–2"
    assert chunks[1].section == "Steps 3–4"
    assert "Kenmore Elite HE3" in chunks[0].text
    assert "Tools: Torx T20, Towel" in chunks[0].text
    assert chunks[0].chunk_id != chunks[1].chunk_id
    assert chunk_guide(doc_id="empty", source="okf", category="Oven", model="X", title="T", steps=[]) == []


def test_hinglish_fts_expansion_and_filter_validation():
    expanded = fts_query_text("वाशिंग मशीन स्पिन नहीं कर रही!")
    assert "washing machine" in expanded
    assert "spin" in expanded
    assert _filter_expression(category="Washing Machine", source="ifixit-appliance") == (
        "category = 'Washing Machine' AND source = 'ifixit-appliance'"
    )
    assert _filter_expression(category="all") is None
    with pytest.raises(ValueError, match="Unsupported category"):
        _filter_expression(category="Dishwasher'; DROP TABLE knowledge_chunks;--")


def test_category_normalization():
    assert normalize_category("Kenmore Elite HE3", ["Washing Machine", "Appliance"], "Relay fix") == "Washing Machine"
    assert normalize_category("Bose SoundLink", ["Speaker", "Electronics"], "Battery swap") == "TV & Audio"
    assert normalize_category("Samsung Eco", ["Frost-Free Refrigerator"], "Cooling issue") == "Refrigerator & Freezer"


def test_rag_api_endpoints_and_status_integration(store, monkeypatch):
    class FakeRagStore:
        def is_ready(self):
            return True

        def stats(self):
            return {
                "ready": True,
                "engine": "lancedb",
                "total_chunks": 11180,
                "total_docs": 3420,
                "categories": {"Washing Machine": 820, "Electronics & Devices": 5500},
                "sources": {"ifixit-appliance": 2180},
                "disk_mb": 22.4,
            }

        def search(self, query, *, category=None, source=None, mode="hybrid", limit=8):
            if category and ";" in category:
                raise ValueError("Unsupported category filter value.")
            return {
                "hits": [
                    {
                        "chunk_id": "abc123",
                        "doc_id": "ifixit-appliance:1",
                        "source": source or "ifixit-appliance",
                        "category": category or "Washing Machine",
                        "model": "Kenmore Elite HE3",
                        "title": "Relay Repair",
                        "section": "Steps 1–3",
                        "language": "en",
                        "url": "https://example.org/guide",
                        "text": "Unplug washer before removing panel.",
                        "steps": ["Unplug washer before removing panel."],
                        "tools": ["Torx T20"],
                        "score": 0.912,
                        "mode": mode,
                    }
                ][:limit],
                "latency_ms": 8.4,
                "mode": mode,
                "total_matches": 1,
            }

    fake = FakeRagStore()
    monkeypatch.setattr(server, "get_rag_store", lambda: fake)
    monkeypatch.setattr(server.database, "healthy", lambda: True)

    async def fake_llm():
        return False

    monkeypatch.setattr(server, "llm_ready", fake_llm)
    with TestClient(server.app) as client:
        status_data = client.get("/api/status").json()
        assert status_data["rag_chunks"] == 11180
        assert status_data["rag_docs"] == 3420

        stats_res = client.get("/api/rag/stats")
        assert stats_res.status_code == 200
        assert stats_res.json()["engine"] == "lancedb"

        search_res = client.get("/api/rag/search", params={"q": "washer door lock", "mode": "hybrid", "limit": 4})
        assert search_res.status_code == 200
        payload = search_res.json()
        assert payload["ready"] is True
        assert payload["hits"][0]["model"] == "Kenmore Elite HE3"
        assert payload["latency_ms"] == 8.4

        bad_filter = client.get("/api/rag/search", params={"q": "washer", "category": "Dishwasher;DROP"})
        assert bad_filter.status_code == 400


@pytest.mark.asyncio
async def test_rag_voice_routing_grounds_open_appliance_without_bypassing_aster_manuals(store):
    class FakeRagStore:
        def __init__(self):
            self.queries = []

        def search(self, query, *, category=None, source=None, mode="hybrid", limit=3):
            self.queries.append(query)
            return {
                "hits": [
                    {
                        "chunk_id": "washer-1",
                        "doc_id": "hinglish-faq:washer-spin",
                        "source": "hinglish-faq",
                        "category": "Washing Machine",
                        "model": "Kenmore Elite HE3 Washer",
                        "title": "Drain filter and door lock check",
                        "section": "Steps 1–2",
                        "language": "en",
                        "url": "",
                        "text": "Clean the lower drain trap and verify the door latch clicks firmly.",
                        "steps": ["Clean the lower drain trap and verify the door latch clicks firmly."],
                        "tools": ["Towel", "Flathead screwdriver"],
                        "okf_path": "guides/hinglish-faq/washing-machine/washer-spin.md",
                        "okf_sha256": "deadbeef1234567890abcdef",
                        "okf_doc_type": "okf_repair_guide",
                        "score": 0.89,
                        "mode": mode,
                    }
                ],
                "latency_ms": 5.2,
                "mode": mode,
                "total_matches": 1,
            }

    from pipecat.frames.frames import LLMContextFrame, LLMTextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.frame_processor import FrameDirection
    from voiceops.response_guards import RESPONSE_ID, _response_scope

    events = []
    dialogue = Dialogue(events.append, language="en")
    fake_rag = FakeRagStore()
    flow = BookingWorkflow("rag-voice", dialogue, store, rag_store=fake_rag)
    llm = BookingLLM(dialogue, flow, api_key="local")

    class FakeCompletions:
        async def create(self, **kwargs):
            return type(
                "Resp",
                (),
                {
                    "choices": [
                        type(
                            "Choice",
                            (),
                            {
                                "message": type(
                                    "Msg",
                                    (),
                                    {
                                        "content": "For the Kenmore Elite HE3 Washer, clean the lower drain trap and confirm the door latch clicks shut.",
                                        "tool_calls": None,
                                    },
                                )()
                            },
                        )()
                    ]
                },
            )()

    monkeypatch_client = type("Client", (), {"chat": type("Chat", (), {"completions": FakeCompletions()})()})()
    llm._client = monkeypatch_client
    captured = []

    async def fake_push(frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, LLMTextFrame):
            captured.append(frame.text)

    llm.push_frame = fake_push

    # Open-domain Kenmore washing machine query resolves through LanceRAGStore cleanly
    q1 = "My Kenmore washing machine door lock won't spin"
    rid1 = dialogue.begin_response(q1)
    frame1 = LLMContextFrame(LLMContext([{"role": "system", "content": "test"}, {"role": "user", "content": q1}]))
    token1 = _response_scope.set(rid1)
    try:
        await llm._process_context(frame1.context)
    finally:
        _response_scope.reset(token1)
    assert fake_rag.queries == [q1]
    assert "Kenmore Elite HE3 Washer" in captured[-1]
    assert any(ev["event"] == "tool_finished" and ev.get("name") == "search_knowledge_base" for ev in events)
    assert dialogue.response.sources
    assert dialogue.response.sources[0]["okf_path"] == "guides/hinglish-faq/washing-machine/washer-spin.md"
    assert dialogue.response.sources[0]["checksum"] == "deadbeef1234567890abcdef"

    # Unbranded dishwasher error code MUST still require exact reviewed model label via ManualSupport
    q2 = "My dishwasher shows E24."
    rid2 = dialogue.begin_response(q2)
    frame2 = LLMContextFrame(LLMContext([{"role": "system", "content": "test"}, {"role": "user", "content": q2}]))
    token2 = _response_scope.set(rid2)
    try:
        await llm._process_context(frame2.context)
    finally:
        _response_scope.reset(token2)
    assert "exact model on the appliance label" in captured[-1].lower()
    assert len(fake_rag.queries) == 1


def test_compile_okf_rag_vault_validates_graph_and_api(tmp_path, monkeypatch):
    from voiceops.okf import OKF_ROOT

    local_root = Path("runtime/rag/_test_okf")
    local_tmp = local_root / "okf"
    guides = [
        {
            "doc_id": "ifixit-appliance:42",
            "source": "ifixit-appliance",
            "category": "Washing Machine",
            "model": "Kenmore Elite HE3",
            "title": "Relay Repair Guide",
            "steps": ["Unplug the washer cleanly.", "Inspect relay solder joints."],
            "tools": ["Torx T20"],
            "url": "https://example.org/42",
            "language": "en",
        }
    ]
    import shutil
    shutil.rmtree(local_root, ignore_errors=True)
    try:
        compiled = compile_rag_okf_bundle(guides, okf_dir=local_tmp, core_okf_dir=OKF_ROOT, validate=True)
        assert compiled["guide_documents"] == 1
        assert compiled["total_documents"] >= 20
        chunks = chunk_okf_documents(compiled["documents"])
        guide_chunks = [c for c in chunks if c.doc_id == "ifixit-appliance:42"]
        assert len(guide_chunks) == 1
        assert guide_chunks[0].okf_path.startswith("guides/ifixit-appliance/")
        assert len(guide_chunks[0].okf_sha256) == 64

        doc = read_compiled_okf_document(guide_chunks[0].okf_path, okf_dir=local_tmp)
        assert doc and doc["sha256"] == guide_chunks[0].okf_sha256
        assert read_compiled_okf_document("../outside.md", okf_dir=local_tmp) is None

        manifest_path = build_okf_manifest_index(compiled["documents"], okf_dir=local_tmp)
        assert manifest_path.is_file()
        monkeypatch.setattr(
            server,
            "list_compiled_okf_index",
            lambda q="", doc_type="all", limit=80: {
                "ready": True,
                "total": 1,
                "doc_types": {"okf_repair_guide": 1},
                "documents": [{"path": guide_chunks[0].okf_path, "doc_type": "okf_repair_guide", "title": "Relay Repair Guide", "tags": ["washing-machine"], "metadata": {}, "sha256": guide_chunks[0].okf_sha256}],
            },
        )
        with TestClient(server.app) as client:
            idx = client.get("/api/rag/okf").json()
            assert idx["ready"] is True and idx["total"] == 1
            assert client.get("/api/rag/okf/missing/doc.md").status_code == 404
    finally:
        shutil.rmtree(local_root, ignore_errors=True)


def test_live_lancedb_rag_database_serves_english_and_hinglish_queries():
    from voiceops.rag_store import live_rag_store

    rag = live_rag_store()
    if rag is None:
        pytest.skip("Optional runtime LanceDB RAG index not populated.")
    stats = rag.stats()
    assert stats["total_chunks"] >= 1000
    assert stats.get("okf_verified") is True
    en = rag.search("washing machine door lock control board relay", mode="hybrid", limit=3)
    assert en["hits"]
    assert en["hits"][0]["okf_path"] and len(en["hits"][0]["okf_sha256"]) == 64
    verified = read_compiled_okf_document(en["hits"][0]["okf_path"])
    assert verified and verified["sha256"] == en["hits"][0]["okf_sha256"]
    assert any("washer" in (h["model"] + h["title"] + h["category"]).lower() or "washing machine" in h["category"].lower() for h in en["hits"])
    hi = rag.search("वाशिंग मशीन स्पिन नहीं कर रही", mode="hybrid", limit=3)
    assert hi["hits"]
    assert any("washing machine" in h["category"].lower() or "washer" in h["text"].lower() for h in hi["hits"])


def test_cloud_bm25_and_render_cloud_demo_endpoints(tmp_path, monkeypatch):
    from voiceops import database
    from voiceops.okf import OKF_ROOT
    from voiceops.rag_store import CloudBM25RAGStore, export_cloud_bm25_bundle

    # Test DATABASE_URL override in connection_options without opening a live socket
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example:5432/voiceops")
    opts = database.connection_options()
    assert opts["conninfo"] == "postgresql://user:pass@db.example:5432/voiceops"
    monkeypatch.delenv("DATABASE_URL")

    # Build isolated OKF + BM25 bundle in tmp_path (never mutating runtime/rag/)
    okf_dir = tmp_path / "okf"
    compiled = compile_rag_okf_bundle(
        [
            {
                "doc_id": "hinglish-faq:washer-spin",
                "source": "hinglish-faq",
                "category": "Washing Machine",
                "model": "Front-Load Washer",
                "title": "Washing machine not spinning (वाशिंग मशीन स्पिन)",
                "steps": ["Clean the drain pump filter and check the door latch switch."],
                "tools": ["Towel"],
                "language": "hinglish",
            }
        ],
        okf_dir=okf_dir,
        core_okf_dir=OKF_ROOT,
        validate=True,
    )
    chunks = chunk_okf_documents(compiled["documents"])
    summary = export_cloud_bm25_bundle(chunks, rag_dir=tmp_path)
    assert summary["engine"] == "okf-bm25" and summary["okf_verified"] is True

    cloud_store = CloudBM25RAGStore(tmp_path)
    assert cloud_store.is_ready()
    en = cloud_store.search("washer door latch drain pump", limit=3)
    assert en["hits"] and en["hits"][0]["okf_sha256"]
    hi = cloud_store.search("वाशिंग मशीन स्पिन नहीं कर रही", limit=3)
    assert hi["hits"] and any("washing machine" in h["category"].lower() for h in hi["hits"])

    monkeypatch.setenv("VOICEOPS_CLOUD_DEMO", "1")
    assert server._allowed_hosts() == ["*"]
    monkeypatch.setattr(server.database, "healthy", lambda: False)
    monkeypatch.setattr(server, "get_rag_store", lambda: cloud_store)

    async def fake_llm():
        return False

    monkeypatch.setattr(server, "llm_ready", fake_llm)
    with TestClient(server.app) as client:
        st = client.get("/api/status")
        assert st.status_code == 200 and st.json()["cloud_demo"] is True and st.json()["okf_documents"] == 20
        know = client.get("/api/knowledge")
        assert know.status_code == 200 and len(know.json()["documents"]) == 20
        assert client.get("/api/knowledge/index.md").status_code == 200
        assert client.get("/api/bookings").json()["cloud_demo"] is True
        assert client.get("/api/cases").json() == {"cases": []}
        assert client.get("/api/handoffs").json() == {"handoffs": []}
        hist = client.get("/api/history")
        assert hist.status_code == 200 and hist.json()["sessions"]
        sid = hist.json()["sessions"][0]["id"]
        assert client.get(f"/api/history/{sid}").status_code == 200
        assert client.get(f"/api/history/{sid}/trace").status_code == 200
        rag_res = client.get("/api/rag/search", params={"q": "Aster D100 E24"})
        assert rag_res.status_code == 200 and rag_res.json()["hits"]
        passages = server._cloud_manual_passages()
        pid = next(iter(passages))
        assert client.get(f"/api/manuals/passages/{pid}").status_code == 200
        assert client.get(f"/api/manuals/passages/{pid}/pdf").headers["content-type"] == "application/pdf"
