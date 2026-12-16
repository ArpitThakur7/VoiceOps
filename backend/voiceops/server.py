"""Local FastAPI server with one-session admission and explicit cleanup."""
import asyncio
from contextlib import asynccontextmanager, suppress
from functools import lru_cache
import json
import logging
import os
import sys
import uuid
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from loguru import logger as pipeline_logger

from voiceops.config import LLM_URL, ROOT, WEB_DIST, missing_assets
from voiceops import database
from voiceops.bookings import BookingError, BookingStore
from voiceops.workflow import BookingWorkflow, database_call
from voiceops.dialogue import Dialogue
from voiceops.recovery import RecoveryWorker
from voiceops.timeline import TimelineStore, TimelineRecorder
from voiceops.handoffs import HandoffStore
from voiceops.cases import CaseStore
from voiceops.telemetry import build_otlp_trace, export_session_trace
from voiceops.label_photo import label_candidate, read_label
from subprocess import TimeoutExpired

logger = logging.getLogger(__name__)
# Pipecat's debug logs include transcripts and prompts; keep them off by default.
pipeline_logger.remove()
pipeline_logger.add(sys.stderr, level="INFO")


class Offer(BaseModel):
    language: Literal["en", "hi", "hinglish"] = "en"
    sdp: str = Field(min_length=10, max_length=64000)
    type: str = Field(pattern="^offer$")


class ToolRequest(BaseModel):
    name: Literal["lookup_service", "check_availability", "prepare_booking", "list_bookings", "select_booking"]
    arguments: dict


class Confirmation(BaseModel):
    proposal_id: uuid.UUID
    revision: int = Field(ge=0, strict=True)


class BookingChange(BaseModel):
    booking_id: uuid.UUID
    booking_revision: int = Field(ge=1, strict=True)
    intent: Literal["cancel", "reschedule"]


class HandoffRequest(BaseModel):
    question: str = Field(default="", max_length=1000)


class HandoffMessage(BaseModel):
    request_id: uuid.UUID
    sender: Literal["caller", "operator"]
    body: str = Field(min_length=1, max_length=2000, pattern=r"\S")


class SessionManager:
    def __init__(self):
        self.session_id = None
        self.connection = None
        self.task = None
        self.workflow = None
        self.recorder = None
        self.lock = asyncio.Lock()

    async def reserve(self):
        async with self.lock:
            if self.session_id:
                raise HTTPException(409, "A conversation is already active. End it before starting another.")
            self.session_id = uuid.uuid4().hex
            return self.session_id

    async def stop(self, session_id):
        async with self.lock:
            if session_id != self.session_id:
                return
            try:
                if self.connection:
                    try:
                        await self.connection.disconnect()
                    except Exception:
                        logger.warning("WebRTC disconnect error during session stop", exc_info=True)
                if self.task and self.task is not asyncio.current_task():
                    self.task.cancel()
                    try:
                        await self.task
                    except asyncio.CancelledError:
                        pass
                    except Exception:
                        logger.warning("Pipeline task error during session stop", exc_info=True)
                if self.workflow:
                    try:
                        await self.workflow.close()
                    except BookingError:
                        pass
                    except Exception:
                        logger.warning("Workflow close error during session stop", exc_info=True)
                if self.recorder:
                    try:
                        if self.workflow:
                            self.workflow.dialogue.emit("session_ended")
                        await self.recorder.close()
                        if os.environ.get("VOICEOPS_TRACE_DIR", "").strip():
                            with suppress(BookingError, OSError):
                                saved = await database_call(timeline.read, session_id)
                                export_session_trace(saved)
                    finally:
                        self.recorder = None
            finally:
                self.session_id = self.connection = self.task = None
                self.workflow = None
                self.recorder = None


manager = SessionManager()
timeline = TimelineStore()
handoffs = HandoffStore()


async def llm_ready():
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get(LLM_URL.removesuffix("/v1") + "/health")
            return response.status_code == 200
    except httpx.HTTPError:
        return False


def _prewarm_manuals():
    from voiceops.manual_semantic import live_manual_library
    from voiceops.rag_store import live_rag_store
    library = live_manual_library(database.connect)
    if hasattr(library, "warm"):
        library.warm()
    live_rag_store()


def get_rag_store():
    from voiceops.rag_store import LanceRAGStore, live_rag_store
    return live_rag_store() or LanceRAGStore()


async def _prewarm_speech():
    if missing_assets("en"):
        return
    try:
        from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection  # noqa: F401
        from voiceops.pipeline import warm_speech_services, warm_bilingual_tts
        await asyncio.to_thread(warm_speech_services, "en")
        if not missing_assets("hinglish"):
            await asyncio.to_thread(warm_bilingual_tts)
        await asyncio.to_thread(_prewarm_manuals)
    except Exception:
        logger.warning("Background speech prewarm skipped", exc_info=True)


def _is_cloud_demo() -> bool:
    return os.environ.get("VOICEOPS_CLOUD_DEMO", "").strip() == "1"


def _cloud_mode_only() -> bool:
    return _is_cloud_demo() and not database.healthy()


def _allowed_hosts() -> list[str]:
    configured = [item.strip() for item in os.environ.get("VOICEOPS_ALLOWED_HOSTS", "").split(",") if item.strip()]
    if configured:
        return list(dict.fromkeys(["localhost", "127.0.0.1", "testserver", *configured]))
    if _is_cloud_demo() or os.environ.get("RENDER"):
        # Render internal health checks send pod IP Host headers; edge proxy handles public host routing.
        return ["*"]
    hosts = ["localhost", "127.0.0.1", "testserver"]
    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if render_host:
        hosts.append(render_host)
    return list(dict.fromkeys(hosts))


@lru_cache(maxsize=1)
def _load_static_okf():
    from voiceops.okf import OKF_ROOT, load_bundle
    return load_bundle(OKF_ROOT, project_root=ROOT)


def _load_static_okf_bundle():
    return _load_static_okf()["documents"]


@lru_cache(maxsize=1)
def _cloud_manual_passages() -> dict[str, tuple[dict, bytes]]:
    from hashlib import sha256
    from uuid import NAMESPACE_URL, uuid5

    passages_by_id: dict[str, tuple[dict, bytes]] = {}
    for manual in _load_static_okf()["manuals"]:
        pdf_bytes = manual["pdf_path"].read_bytes()
        checksum = sha256(pdf_bytes).hexdigest()
        for spec in manual["passages"]:
            context = [manual["model_id"], manual["revision"], checksum, spec["page"], spec["section"], spec["text"]]
            pid = uuid5(NAMESPACE_URL, json.dumps(context, ensure_ascii=False)).hex
            row = {
                "passage_id": pid,
                "model_id": manual["model_id"],
                "revision": manual["revision"],
                "sha256": checksum,
                "page": spec["page"],
                "section": spec["section"],
                "text": spec["text"],
                "error_code": spec.get("error_code"),
                "steps": [{"id": f"{pid}.{i}", "text": step} for i, step in enumerate(spec["steps"], 1)],
            }
            passages_by_id[pid] = (row, pdf_bytes)
    return passages_by_id


def _cloud_okf_list() -> list[dict]:
    docs = _load_static_okf_bundle()
    return [
        {
            "path": doc.path,
            "doc_type": doc.doc_type,
            "title": doc.title,
            "tags": list(doc.tags),
            "metadata": doc.metadata,
            "sha256": doc.sha256,
            "updated_at": str(doc.metadata.get("timestamp") or ""),
        }
        for doc in sorted(docs.values(), key=lambda d: d.path)
    ]


def _cloud_okf_doc(doc_path: str) -> dict | None:
    clean = doc_path.strip().lstrip("/")
    doc = _load_static_okf_bundle().get(clean)
    if not doc:
        return None
    return {
        "path": doc.path,
        "doc_type": doc.doc_type,
        "title": doc.title,
        "tags": list(doc.tags),
        "metadata": doc.metadata,
        "body": doc.body,
        "sha256": doc.sha256,
        "updated_at": str(doc.metadata.get("timestamp") or ""),
    }


def _showcase_dir():
    dist_dir = WEB_DIST / "showcase"
    return dist_dir if (dist_dir / "index.json").is_file() else (ROOT / "apps" / "web" / "public" / "showcase")


def _cloud_showcase_index() -> list[dict]:
    index = _showcase_dir() / "index.json"
    if not index.is_file():
        return []
    return json.loads(index.read_text(encoding="utf-8")).get("sessions", [])


def _cloud_showcase_session(session_id: str) -> dict | None:
    if not re_uuid_safe(session_id):
        return None
    path = _showcase_dir() / f"{session_id}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _cloud_showcase_trace(session_id: str) -> dict | None:
    if not re_uuid_safe(session_id):
        return None
    path = _showcase_dir() / f"{session_id}.otel.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def re_uuid_safe(value: str) -> bool:
    return bool(value) and value.replace("-", "").isalnum()


@asynccontextmanager
async def lifespan(app):
    cloud_only = await asyncio.to_thread(_cloud_mode_only)
    enabled = getattr(app.state, "recovery_enabled", True) and not cloud_only
    recovery = asyncio.create_task(RecoveryWorker().run()) if enabled else None
    prewarm = asyncio.create_task(_prewarm_speech()) if enabled else None
    try:
        yield
    finally:
        await manager.stop(manager.session_id)
        for task in (recovery, prewarm):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


app = FastAPI(title="VoiceOps", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts())


@app.exception_handler(BookingError)
async def booking_error(request, error):
    return JSONResponse({"detail": str(error), "code": error.code},
                        status_code=503 if error.code == "database_unavailable" else 409)


def session_workflow(session_id):
    if session_id != manager.session_id or not manager.workflow or manager.workflow.closed:
        raise HTTPException(404, "This session has ended. Start a new conversation.")
    return manager.workflow


@app.middleware("http")
async def local_origin_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin:
        allowed_origins = {"http://localhost:8080", "http://127.0.0.1:8080", "http://localhost:5173", "http://127.0.0.1:5173"}
        render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if render_url:
            allowed_origins.add(render_url)
        host = request.headers.get("host", "")
        same_cloud_origin = (_is_cloud_demo() or bool(os.environ.get("RENDER"))) and host and origin in {
            f"https://{host}",
            f"http://{host}",
        }
        if origin not in allowed_origins and not same_cloud_origin:
            return JSONResponse({"detail": "Open VoiceOps from its local address."}, status_code=403)
    return await call_next(request)


@app.get("/api/status")
async def status():
    missing = missing_assets()
    cloud_demo = _is_cloud_demo()
    ready = False if cloud_demo and missing else await llm_ready()
    db_ready = await asyncio.to_thread(database.healthy)
    okf_documents = 0
    rag_chunks = 0
    rag_docs = 0
    if db_ready:
        from voiceops.manuals import ManualLibrary
        with suppress(BookingError):
            okf_documents = len(await database_call(ManualLibrary().okf_documents))
    elif cloud_demo:
        with suppress(Exception):
            okf_documents = len(await asyncio.to_thread(_cloud_okf_list))
    with suppress(Exception):
        rag = await asyncio.to_thread(get_rag_store().stats)
        rag_chunks = int(rag.get("total_chunks") or 0)
        rag_docs = int(rag.get("total_docs") or 0)
    return {"ready": not missing and ready and db_ready, "missing_assets": missing, "llm_ready": ready,
            "database_ready": db_ready,
            "cloud_demo": cloud_demo,
            "multilingual_ready": not missing_assets("hinglish"),
            "okf_documents": okf_documents,
            "rag_chunks": rag_chunks,
            "rag_docs": rag_docs,
            "busy": manager.session_id is not None,
            "models": {"stt": "Whisper small.en", "llm": "Qwen3 4B · Q4_K_M", "tts": "Kokoro 82M · af_heart"}}


@app.post("/api/offer")
async def offer(body: Offer):
    if body.language != "en" and missing_assets(body.language):
        raise HTTPException(503, "Hindi speech assets are missing. Run setup.ps1 to install multilingual Whisper.")
    if missing_assets(body.language) or not await llm_ready() or not await asyncio.to_thread(database.healthy):
        raise HTTPException(503, "Local models are unavailable. Run setup.ps1 and start.ps1.")
    session_id = await manager.reserve()
    try:
        from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
        from voiceops.pipeline import load_speech_services, run_voice_session
        speech_services = await asyncio.to_thread(load_speech_services, body.language)
        connection = SmallWebRTCConnection(ice_servers=[])
        manager.connection = connection
        await database_call(timeline.start, session_id)
        recorder = TimelineRecorder(timeline, session_id, connection.send_app_message)
        from voiceops.manual_semantic import live_manual_library
        manual_library = await asyncio.to_thread(live_manual_library, database.connect)
        dialogue = Dialogue(recorder.send, language=body.language)
        manager.workflow = BookingWorkflow(session_id, dialogue, manual_library=manual_library)
        manager.recorder = recorder
        workflow = manager.workflow
        dialogue.emit("session_started", language=body.language)
        await connection.initialize(sdp=body.sdp, type=body.type)

        async def run():
            try:
                await run_voice_session(connection, speech_services, dialogue, workflow)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Voice session failed")
                dialogue.emit("error", message="The speech pipeline stopped. Check the server log and reconnect.")
            finally:
                connection.send_app_message({"type": "voiceops", "event": "connection_lost",
                                             "message": "Session ended. Start a new conversation to continue."})
                # Schedule cleanup outside this task so stop() can await it safely.
                asyncio.create_task(manager.stop(session_id))

        manager.task = asyncio.create_task(run())
        return {**connection.get_answer(), "session_id": session_id}
    except BaseException:
        await manager.stop(session_id)
        raise


@app.delete("/api/sessions/{session_id}")
async def stop(session_id: str):
    await manager.stop(session_id)
    return {"stopped": True}


@app.get("/api/services")
async def services():
    return {"services": await database_call(BookingStore().services)}


@app.post("/api/sessions/{session_id}/receiver-audio/{response_id}")
async def receiver_audio(session_id: str, response_id: int):
    session_workflow(session_id).dialogue.receiver_ack(response_id)
    return {"received": True}


@app.get("/api/history")
async def history():
    if await asyncio.to_thread(_cloud_mode_only):
        return {"sessions": await asyncio.to_thread(_cloud_showcase_index)}
    return {"sessions": await database_call(timeline.recent)}


@app.get("/api/manuals/passages/{passage_id}")
async def manual_passage(passage_id: str):
    if await asyncio.to_thread(_cloud_mode_only):
        found = await asyncio.to_thread(lambda: _cloud_manual_passages().get(passage_id))
        if not found:
            raise HTTPException(404, "This approved manual passage could not be found.")
        return found[0]
    from voiceops.manuals import ManualLibrary
    passage = await database_call(ManualLibrary().passage, passage_id)
    if not passage:
        raise HTTPException(404, "This approved manual passage could not be found.")
    return passage


@app.get("/api/manuals/passages/{passage_id}/pdf")
async def manual_pdf(passage_id: str):
    if await asyncio.to_thread(_cloud_mode_only):
        found = await asyncio.to_thread(lambda: _cloud_manual_passages().get(passage_id))
        if not found:
            raise HTTPException(404, "This manual revision could not be found.")
        return Response(found[1], media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"})
    from voiceops.manuals import ManualLibrary
    pdf = await database_call(ManualLibrary().pdf, passage_id)
    if pdf is None:
        raise HTTPException(404, "This manual revision could not be found.")
    return Response(pdf, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"})


@app.get("/api/knowledge")
async def knowledge_index():
    if await asyncio.to_thread(_cloud_mode_only):
        return {"documents": await asyncio.to_thread(_cloud_okf_list)}
    from voiceops.manuals import ManualLibrary
    return {"documents": await database_call(ManualLibrary().okf_documents)}


@app.get("/api/knowledge/{doc_path:path}")
async def knowledge_document(doc_path: str):
    if await asyncio.to_thread(_cloud_mode_only):
        doc = await asyncio.to_thread(_cloud_okf_doc, doc_path)
        if not doc:
            raise HTTPException(404, "OKF document not found.")
        return doc
    from voiceops.manuals import ManualLibrary
    doc = await database_call(ManualLibrary().okf_document, doc_path)
    if not doc:
        raise HTTPException(404, "OKF document not found.")
    return doc


@app.get("/api/rag/stats")
async def rag_stats():
    try:
        return await asyncio.to_thread(get_rag_store().stats)
    except Exception:
        return {"ready": False, "engine": "lancedb", "total_chunks": 0, "total_docs": 0, "categories": {}, "sources": {}, "disk_mb": 0.0}


def list_compiled_okf_index(
    q: str = "",
    doc_type: str = "all",
    limit: int = 80,
) -> dict:
    from voiceops.rag_okf import DEFAULT_RAG_OKF_DIR

    manifest = DEFAULT_RAG_OKF_DIR.parent / "okf_index.json"
    if not manifest.is_file():
        return {"ready": False, "total": 0, "doc_types": {}, "documents": []}
    import json

    docs = json.loads(manifest.read_text(encoding="utf-8"))
    type_counts: dict[str, int] = {}
    for doc in docs:
        t = doc.get("doc_type") or "unknown"
        type_counts[t] = type_counts.get(t, 0) + 1
    needle = q.strip().lower()
    matched = []
    for doc in docs:
        if doc_type != "all" and doc.get("doc_type") != doc_type:
            continue
        if needle:
            meta_vals = " ".join(str(v) for v in (doc.get("metadata") or {}).values())
            haystack = f"{doc.get('title', '')} {doc.get('path', '')} {' '.join(doc.get('tags') or [])} {meta_vals}".lower()
            if needle not in haystack:
                continue
        matched.append(doc)
        if len(matched) >= limit:
            break
    return {
        "ready": True,
        "total": len(docs),
        "doc_types": type_counts,
        "documents": matched,
    }


@app.get("/api/rag/okf")
async def rag_okf_index(
    q: str = Query(default="", max_length=200),
    doc_type: str = Query(default="all", max_length=60),
    limit: int = Query(default=80, ge=1, le=200),
):
    return await asyncio.to_thread(list_compiled_okf_index, q, doc_type, limit)


@app.get("/api/rag/okf/{doc_path:path}")
async def rag_okf_document(doc_path: str):
    from voiceops.rag_okf import read_compiled_okf_document

    doc = await asyncio.to_thread(read_compiled_okf_document, doc_path)
    if not doc:
        raise HTTPException(404, "Compiled OKF document not found.")
    return doc


@app.get("/api/rag/search")
async def rag_search(
    q: str = Query(default="", max_length=300),
    category: str | None = Query(default=None, max_length=120),
    source: str | None = Query(default=None, max_length=120),
    mode: Literal["hybrid", "vector", "fts"] = "hybrid",
    limit: int = Query(default=8, ge=1, le=20),
):
    store = get_rag_store()
    if not await asyncio.to_thread(store.is_ready):
        return {"hits": [], "latency_ms": 0.0, "mode": mode, "total_matches": 0, "ready": False}
    try:
        result = await asyncio.to_thread(store.search, q, category=category, source=source, mode=mode, limit=limit)
        return {**result, "ready": True}
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


@app.get("/api/history/{session_id}")
async def replay(session_id: str):
    if await asyncio.to_thread(_cloud_mode_only):
        saved = await asyncio.to_thread(_cloud_showcase_session, session_id)
        if saved is None:
            raise HTTPException(404, "No saved conversation with this ID.")
        return saved
    saved = await database_call(timeline.read, session_id)
    if saved is None:
        raise HTTPException(404, "No saved conversation with this ID.")
    return saved


@app.get("/api/history/{session_id}/trace")
async def replay_trace(session_id: str):
    if await asyncio.to_thread(_cloud_mode_only):
        trace = await asyncio.to_thread(_cloud_showcase_trace, session_id)
        if trace is None:
            raise HTTPException(404, "No saved conversation with this ID.")
        return trace
    saved = await database_call(timeline.read, session_id)
    if saved is None:
        raise HTTPException(404, "No saved conversation with this ID.")
    return build_otlp_trace(saved)


@app.get("/api/bookings")
async def bookings():
    if await asyncio.to_thread(_cloud_mode_only):
        return {"bookings": [], "demo": True, "cloud_demo": True}
    return {"bookings": await database_call(BookingStore().recent), "demo": True}


@app.get("/api/cases")
async def list_cases():
    if await asyncio.to_thread(_cloud_mode_only):
        return {"cases": []}
    return {"cases": await database_call(CaseStore(database.connect).recent)}


@app.get("/api/cases/{case_id}")
async def case_detail(case_id: uuid.UUID):
    case = await database_call(CaseStore(database.connect).read, case_id)
    if case is None:
        raise HTTPException(404, "Case not found.")
    return case


@app.post("/api/sessions/{session_id}/label")
async def label_photo(session_id: str, request: Request):
    flow = session_workflow(session_id)
    if flow.dialogue.paused:
        raise HTTPException(409, "The operator has taken over this call.")
    flow.label = None
    upload = object()
    flow.label_upload = upload
    case_id = flow.case_id
    epoch = flow.dialogue.speech_epoch
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 5 * 1024 * 1024:
            raise HTTPException(413, "Choose a photo smaller than 5 MB.")
        data.extend(chunk)
    try:
        text = await asyncio.to_thread(read_label, data)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    except (RuntimeError, OSError, TimeoutExpired) as err:
        raise HTTPException(503, "Local OCR could not read the photo. You can say the model number.") from err
    models = await database_call(flow.support.library.resolve_models, text)
    try:
        candidate = label_candidate(text, models)
    except ValueError as err:
        raise HTTPException(422, str(err)) from err
    if (session_workflow(session_id) is not flow or flow.dialogue.paused or flow.dialogue.speech_epoch != epoch
            or flow.label_upload is not upload or flow.case_id != case_id):
        raise HTTPException(409, "The call changed while reading the photo. Select the photo again.")
    flow.label = candidate
    return flow.label


@app.post("/api/sessions/{session_id}/cases/{case_id}/resume")
async def resume_selected_case(session_id: str, case_id: uuid.UUID):
    flow = session_workflow(session_id)
    async with flow.lock:
        response = flow.dialogue.response
        if flow.pending or not response or not response.generation_finished or flow.dialogue.user_speaking or flow.dialogue.bot_speaking:
            raise HTTPException(409, "Finish the current turn and close any pending proposal before switching cases.")
        flow.current(response.id)
        return {"message": await flow.resume_case(str(case_id), response.id)}


@app.post("/api/sessions/{session_id}/handoff")
async def request_operator(session_id: str, body: HandoffRequest):
    ticket = await session_workflow(session_id).request_handoff("screen", body.question.strip())
    return {"session_id": ticket}


@app.get("/api/handoffs")
async def operator_queue():
    if await asyncio.to_thread(_cloud_mode_only):
        return {"handoffs": []}
    return {"handoffs": await database_call(handoffs.queue)}


@app.get("/api/handoffs/{session_id}")
async def read_handoff(session_id: str):
    ticket = await database_call(handoffs.read, session_id)
    if ticket is None:
        raise HTTPException(404, "Operator conversation not found.")
    return ticket


@app.post("/api/handoffs/{session_id}/messages")
async def handoff_message(session_id: str, body: HandoffMessage):
    if not await database_call(handoffs.update, session_id, "message", body.sender, body.body.strip(), body.request_id):
        raise HTTPException(404, "Operator conversation not found.")
    return {"saved": True}


@app.post("/api/handoffs/{session_id}/{action}")
async def change_handoff_state(session_id: str, action: Literal["claim", "resolve"]):
    if not await database_call(handoffs.update, session_id, action):
        raise HTTPException(404, "Operator conversation not found.")
    return {"saved": True}


@app.get("/api/operations")
async def operations():
    return {"operations": await database_call(BookingStore().operations)}


@app.get("/api/operations/{operation_id}")
async def operation_status(operation_id: uuid.UUID):
    operation = await database_call(BookingStore().operation, operation_id)
    if not operation:
        raise HTTPException(404, "No accepted confirmation is recorded for this ID. No recovery action was started.")
    return {"operation": operation}


@app.post("/api/operations/{operation_id}/retry")
async def retry_operation(operation_id: uuid.UUID):
    store = BookingStore()
    if not await database_call(store.operation, operation_id):
        raise HTTPException(404, "Only an already accepted confirmation can be recovered.")
    # No proposal or consent can be created by this endpoint.
    operation = await database_call(store.execute_operation, operation_id)
    return {"operation": operation}


@app.get("/api/sessions/{session_id}/booking")
async def booking_state(session_id: str):
    return await session_workflow(session_id).reconcile()


@app.post("/api/sessions/{session_id}/tools")
async def screen_tool(session_id: str, body: ToolRequest):
    workflow = session_workflow(session_id)
    response = workflow.dialogue.response
    text, result = await workflow.execute(body.name, body.arguments, response.id if response else None, from_screen=True)
    return {"message": text, **result, **workflow.snapshot()}


@app.post("/api/sessions/{session_id}/confirm")
async def confirm_booking(session_id: str, body: Confirmation):
    workflow = session_workflow(session_id)
    receipt = await workflow.confirm_from_screen(str(body.proposal_id), body.revision)
    return JSONResponse({"receipt": receipt, "operation": workflow.operation}, status_code=200 if receipt else 202)


@app.post("/api/sessions/{session_id}/changes")
async def select_change(session_id: str, body: BookingChange):
    return await session_workflow(session_id).select_from_screen(str(body.booking_id), body.booking_revision, body.intent)


if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
