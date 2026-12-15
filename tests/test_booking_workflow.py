import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
import psycopg
from fastapi.testclient import TestClient
from pipecat.processors.aggregators.llm_context import LLMContext

from voiceops.bookings import BookingError
from voiceops.booking_agent import BookingLLM
from voiceops import server
from voiceops.dialogue import Dialogue
from voiceops.languages import detect_turn_language, hindi_reply, hinglish_reply, normalize_identifiers
from voiceops.pipeline import _transcribe_bilingual
from voiceops.response_guards import OwnedKokoro, OwnedLLM, _response_scope
from voiceops.workflow import BookingWorkflow


@pytest.fixture
def workflow(store):
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response("My dishwasher needs a visit.")
    dialogue.finish_generation(dialogue.response.id)
    return BookingWorkflow(uuid4().hex, dialogue, store)


def test_bilingual_manuals_keep_the_reviewed_model_code_and_page(store):
    from voiceops.manuals import ManualLibrary
    library = ManualLibrary(store.connect)
    for model in ("Aster D100", "Aster D200"):
        for passage in library.active_passages(model):
            for step in passage["steps"]:
                rendered = hindi_reply(f"For {model}, page {passage['page']}. {step['text']} Did that help?")
                assert f"{model} के मैनुअल का पन्ना {passage['page']}" in rendered
                assert step["text"] not in rendered
                if "E24" in step["text"]:
                    assert "E24" in rendered
    assert normalize_identifiers("एस्टर डी एक सौ पर ई चौबीस") == "Aster D100 पर E24"
    assert normalize_identifiers("मेरे दिशवाशव की साविस्पी कितनी है") == "मेरे dishwasher की service fee कितनी है"
    fallback = hindi_reply("For your dishwasher, tell me the model and the error code or symptom, or ask for a service visit.")
    assert "dishwasher" in fallback and "मॉडल" in fallback
    assert hindi_reply("Your dishwasher.") == "आपका dishwasher।"


async def draft(workflow):
    rid = workflow.dialogue.response.id
    await workflow.execute("check_availability", {"appliance": "dishwasher", "area": "central"}, rid)
    await workflow.execute("prepare_booking", {"slot_number": 1}, rid)
    return dict(workflow.pending)


@pytest.mark.asyncio
@pytest.mark.parametrize(("raw", "expected"), [
    ("बुकिंग पक्की करें।", True), ("बूकिंग पक्कि करें", True), ("booking confirm karo", True),
    ("Yes confirm booking", True), ("अभी बुक मत करो", False),
    ("बुकिंग पक्की करें?", False), ("अगर सस्ता है तो बुकिंग पक्की करें", False),
    ("समय बदलने की पुष्टि करें", False),
])
async def test_hindi_consent_checks_original_transcript(workflow, raw, expected):
    workflow.dialogue.language = "hinglish"
    await draft(workflow)
    rid = workflow.dialogue.begin_response(raw)
    # Even an incorrect translation that drops a condition cannot authorize a write.
    await workflow.begin_turn("confirm booking", rid)
    assert bool(workflow.store.recent()) == expected


@pytest.mark.asyncio
async def test_model_cannot_invoke_confirmation_and_arbitrary_slots_are_rejected(workflow):
    with pytest.raises(BookingError, match="unavailable"):
        await workflow.execute("confirm_booking", {}, 1)
    with pytest.raises(BookingError, match="Check availability"):
        await workflow.execute("prepare_booking", {"slot_number": 1}, 1)
    with pytest.raises(BookingError, match="supported appliance"):
        await workflow.execute("prepare_booking", {"slot_number": "1"}, 1)
    assert workflow.store.recent() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("utterance", ["yes", "Confirm booking?", "don't confirm booking", "If I say confirm booking", "Confirm booking but change it to an oven"])
async def test_ambiguous_negated_or_changed_confirmation_never_writes(workflow, utterance):
    await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()
    rid = workflow.dialogue.begin_response(utterance)
    await workflow.begin_turn(utterance, rid)
    assert workflow.pending is None
    assert workflow.store.recent() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["That time looks fine. Let me ask my flatmate first.",
                                  "Hold off while I check my calendar.", "Maybe", "Confirm only if it is free"])
async def test_deferred_consent_bypasses_tool_selection(workflow, text):
    proposal = await draft(workflow)
    rid = workflow.dialogue.begin_response(text)
    assert await workflow.begin_turn(text, rid)
    assert workflow.pending is None
    with pytest.raises(BookingError):
        await workflow.confirm_from_screen(proposal["proposal_id"], proposal["revision"])
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_exact_spoken_confirmation_and_screen_retry_are_idempotent(workflow):
    pending = await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()
    rid = workflow.dialogue.begin_response("Confirm booking.")
    answer = await workflow.begin_turn("Confirm booking.", rid)
    assert "is confirmed" in answer
    retry = await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"])
    assert retry == workflow.receipt
    assert len(workflow.store.recent()) == 1


@pytest.mark.asyncio
async def test_speech_blocks_old_screen_confirmation_before_transcription(workflow):
    pending = await draft(workflow)
    workflow.dialogue.user_started()
    workflow.dialogue.user_stopped()  # Transcript has not yet arrived.
    with pytest.raises(BookingError, match="conversation changed"):
        await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"])
    rid = workflow.dialogue.begin_response("I meant my oven.")
    await workflow.begin_turn("I meant my oven.", rid)
    assert workflow.slots == []
    assert workflow.pending is None
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_cancelled_confirmation_finishes_accepted_transaction(workflow, monkeypatch):
    pending = await draft(workflow)
    original = workflow.store.execute_operation
    entered, release = asyncio.Event(), asyncio.Event()
    from voiceops import workflow as module
    original_call = module.database_call
    async def delayed(function, *args):
        if function == original:
            entered.set()
            await release.wait()
        return await original_call(function, *args)
    monkeypatch.setattr(module, "database_call", delayed)
    task = asyncio.create_task(workflow.confirm_from_screen(pending["proposal_id"], pending["revision"]))
    await entered.wait()
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert workflow.receipt is not None
    assert len(workflow.store.recent()) == 1


@pytest.mark.asyncio
async def test_interrupted_lookup_cannot_publish_late_results(workflow, monkeypatch):
    from voiceops import workflow as module
    original_call = module.database_call
    entered, release = asyncio.Event(), asyncio.Event()
    async def delayed(function, *args):
        if function == workflow.store.available:
            entered.set()
            await release.wait()
        return await original_call(function, *args)
    monkeypatch.setattr(module, "database_call", delayed)
    task = asyncio.create_task(workflow.execute("check_availability", {"appliance": "dishwasher"}, 1))
    await entered.wait()
    workflow.dialogue.user_started()
    workflow.dialogue.begin_response("I meant an oven")
    release.set()
    with pytest.raises(BookingError, match="interrupted"):
        await task
    assert workflow.slots == []


@pytest.mark.asyncio
async def test_control_panel_code_needs_consent_and_an_exact_model(workflow, monkeypatch):
    workflow.dialogue.appliance = None
    monkeypatch.setattr(server, "session_workflow", lambda _: workflow)
    readings = iter(["Aster D100 or Aster D200", "Aster D100 E24 E11", "Unknown D700 E24", "E24"])
    monkeypatch.setattr(server, "read_label", lambda _: next(readings))
    with TestClient(server.app) as client:
        for _ in range(3):
            assert client.post("/api/sessions/photo/label", content=b"fixture").status_code == 422
            assert workflow.label is None
        result = client.post("/api/sessions/photo/label", content=b"fixture")
    assert result.json() == {"model_id": None, "error_code": "E24"}
    assert workflow.case_id is None and workflow.support.status == "idle"
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    spoken = []

    async def capture(frame):
        spoken.append(frame.text)
        workflow.dialogue.token(workflow.dialogue.response.id, frame.text)

    async def choose(question, candidates):
        return candidates[0]["step_id"]

    monkeypatch.setattr(service, "push_frame", capture)
    monkeypatch.setattr(service, "_choose_manual_step", choose)
    try:
        for text in ("Use that photo", "My model is Aster D200", "That didn't work. Book someone."):
            token = _response_scope.set(workflow.dialogue.begin_response(text))
            try:
                await service._process_context(LLMContext([]))
            finally:
                _response_scope.reset(token)
    finally:
        await service._client.close()
    assert "exact model" in spoken[0]
    assert workflow.label is None and workflow.support.active_step["section"] == "Rinse aid reminder"
    assert workflow.dialogue.appliance == "dishwasher" and workflow.slots
    assert workflow.support.attempted == [workflow.support.active_step]
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_agent_replaces_unverified_confirmation_claim(workflow, monkeypatch):
    workflow.dialogue.latest_user_text = "Hello"
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def completion(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Your visit is confirmed!", tool_calls=[]))])
    captured = []
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", completion)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(1)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": "Book it"}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert captured[0].startswith("No booking has been saved")
    assert workflow.store.recent() == []


@pytest.mark.asyncio
async def test_appliance_question_keeps_appliance_answer_even_if_model_mentions_availability(workflow, monkeypatch):
    rid = workflow.dialogue.begin_response("My oven is broken. What appliance am I asking about?")
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def completion(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content="Your oven. Would you like me to check availability for a visit?", tool_calls=[]))])
    captured = []
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", completion)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(rid)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": workflow.dialogue.latest_user_text}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert captured == ["Your oven."]


@pytest.mark.asyncio
async def test_llm_api_error_emits_graceful_fallback_without_crashing(workflow, monkeypatch):
    import httpx
    from openai import APIConnectionError
    rid = workflow.dialogue.begin_response("Check my dishwasher please.")
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def broken(**kwargs):
        raise APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:8081/v1/chat/completions"))
    captured, events = [], []
    workflow.dialogue.send = events.append
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", broken)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(rid)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": workflow.dialogue.latest_user_text}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert any(e["event"] == "booking_error" and e["code"] == "llm_unavailable" for e in events)
    assert captured and "restarting" in captured[0]


@pytest.mark.asyncio
async def test_slot_selection_requires_actual_tool_execution(workflow, monkeypatch):
    await draft(workflow)
    workflow.pending = None
    workflow.dialogue.latest_user_text = "Prepare the first slot."
    service = BookingLLM(workflow.dialogue, workflow, api_key="local")
    async def completion(**kwargs):
        assert kwargs["tool_choice"]["function"]["name"] == "prepare_booking"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Review your proposal.", tool_calls=[]))])
    captured = []
    async def capture(frame, *args):
        captured.append(frame.text)
    monkeypatch.setattr(service._client.chat.completions, "create", completion)
    monkeypatch.setattr(service, "push_frame", capture)
    token = _response_scope.set(1)
    try:
        await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": "Prepare the first slot."}]))
    finally:
        _response_scope.reset(token)
        await service._client.close()
    assert "not completed" in captured[0]
    assert workflow.pending is None
    assert workflow.store.recent() == []


def test_api_requires_current_session_and_rejects_invalid_confirmation(store, monkeypatch):
    from voiceops import server
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response("dishwasher")
    workflow = BookingWorkflow("capability", dialogue, store)
    monkeypatch.setattr(server.manager, "session_id", "capability")
    monkeypatch.setattr(server.manager, "workflow", workflow)
    with TestClient(server.app) as client:
        body = {"proposal_id": str(uuid4()), "revision": 1}
        assert client.post("/api/sessions/wrong/confirm", json=body).status_code == 404
        assert client.post("/api/sessions/capability/confirm", json=body).status_code == 409
        assert client.post("/api/sessions/capability/confirm", json=body, headers={"origin": "https://example.com"}).status_code == 403
        assert client.post("/api/sessions/capability/tools", json={"name": "confirm_booking", "arguments": {}}).status_code == 422
        assert client.post("/api/sessions/capability/confirm", json={**body, "revision": "1"}).status_code == 422
    assert store.recent() == []


def test_screen_api_proposal_confirmation_and_duplicate_receipt(store, monkeypatch):
    from voiceops import server
    dialogue = Dialogue(lambda value: None)
    dialogue.begin_response()
    dialogue.finish_generation(1)
    workflow = BookingWorkflow("screen", dialogue, store)
    monkeypatch.setattr(server.manager, "session_id", "screen")
    monkeypatch.setattr(server.manager, "workflow", workflow)
    monkeypatch.setattr(server, "BookingStore", lambda: store)
    with TestClient(server.app) as client:
        path = "/api/sessions/screen"
        lookup = client.post(path + "/tools", json={"name": "check_availability", "arguments": {"appliance": "dishwasher", "area": "north"}})
        assert lookup.status_code == 200 and len(lookup.json()["slots"]) == 4
        review = client.post(path + "/tools", json={"name": "prepare_booking", "arguments": {"slot_number": 2}})
        assert review.status_code == 200
        pending = review.json()["proposal"]
        assert client.get("/api/bookings").json()["bookings"] == []
        body = {"proposal_id": pending["proposal_id"], "revision": pending["revision"]}
        first = client.post(path + "/confirm", json=body)
        second = client.post(path + "/confirm", json=body)
        assert first.status_code == second.status_code == 200
        assert first.json()["receipt"] == second.json()["receipt"]
        assert len(client.get("/api/bookings").json()["bookings"]) == 1


@pytest.mark.asyncio
async def test_database_failure_never_emits_a_success_receipt(workflow, monkeypatch):
    pending = await draft(workflow)
    def unavailable(*args):
        raise psycopg.OperationalError("connection lost")
    monkeypatch.setattr(workflow.store, "execute_operation", unavailable)
    assert await workflow.confirm_from_screen(pending["proposal_id"], pending["revision"]) is None
    assert workflow.operation["status"] == "pending"
    assert workflow.receipt is None
    assert workflow.store.recent() == []


def test_hindi_phonetic_normalization_and_grounded_translation():
    assert normalize_identifiers("मेरे दिष्वाशर का दिसपले खाली हूँँँँ") == "मेरे dishwasher का display खाली हूँ"
    assert normalize_identifiers("मेरा आस्तर दी 100 दिष्वाश्या एद 24 दिखा रहा है") == "मेरा Aster D100 dishwasher E24 दिखा रहा है"
    assert normalize_identifiers("मुझे आपर एर से बात करनी है") == "मुझे operator से बात करनी है"
    assert BookingLLM._grounded_translation("Mera Aster D100 shows E24", "My Aster D100 shows E24")
    assert not BookingLLM._grounded_translation("Mera Aster D100 shows E24", "My Aster D200 shows E24")
    assert BookingLLM._grounded_translation("Mera Aster D one hundred", "My Aster D100")
    assert not BookingLLM._grounded_translation("Mera dishwasher kharab hai", "My Aster D200 is broken")


def test_turn_language_detection_and_hinglish_replies():
    assert detect_turn_language("My dishwasher shows E24") == "en"
    assert detect_turn_language("The rubber band inside is loose") == "en"
    assert detect_turn_language("Mera dishwasher chal nahi raha bhai") == "hinglish"
    assert detect_turn_language("Haanji awaz aa rahi hai") == "hinglish"
    assert detect_turn_language("मेरा dishwasher काम नहीं कर रहा") == "hinglish"
    assert "लेबल" in hinglish_reply("What is the exact model on the appliance label? I need one model to look up its manual.")
    assert "499 रुपये" in hinglish_reply("The demo dishwasher diagnostic visit costs 499 rupees and lasts 60 minutes.")


@pytest.mark.asyncio
async def test_hinglish_conversation_adapts_english_hinglish_and_guards_unsafe_repairs(store, monkeypatch):
    dialogue = Dialogue(lambda value: None, language="hinglish")
    flow = BookingWorkflow("hinglish-chat", dialogue, store)
    service = BookingLLM(dialogue, flow, api_key="local")
    captured = []

    async def capture(self_llm, frame, direction=None):
        captured.append(frame.text)

    async def fake_english_request(raw):
        return {
            "मेरा dishwasher काम नहीं कर रहा": "My dishwasher is not working.",
            "कोई अजीब सी गंध आ रही है": "There is a strange burning smell.",
            "Aster D100": "Aster D100",
        }.get(raw, raw)

    replies = iter([
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content="Hi! I'm doing well. How can I help with your appliance today?", tool_calls=[]))]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content="Unplug the machine and open the back panel with a screwdriver.", tool_calls=[]))]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content="Sure, let's continue in English. What error code do you see?", tool_calls=[]))]),
    ])

    async def fake_completion(**kwargs):
        return next(replies)

    monkeypatch.setattr(OwnedLLM, "push_frame", capture)
    monkeypatch.setattr(service, "_english_request", fake_english_request)
    monkeypatch.setattr(service._client.chat.completions, "create", fake_completion)
    try:
        for turn in ("Hello, how are you?", "कोई अजीब सी गंध आ रही है", "Aster D100", "Speak in English please"):
            rid = dialogue.begin_response(turn)
            dialogue.finish_generation(rid)
            token = _response_scope.set(rid)
            try:
                await service._process_context(LLMContext([{"role": "system", "content": "demo"}, {"role": "user", "content": turn}]))
            finally:
                _response_scope.reset(token)
    finally:
        await service._client.close()

    assert captured[0] == "Hi! I'm doing well. How can I help with your appliance today?"
    assert "model और issue बताइए" in captured[1]
    assert dialogue.reply_language == "en"  # switched back only on explicit English turn
    assert captured[2] == "आपके Aster D100 पर कौन सा error code या issue आ रहा है?"
    assert captured[3].startswith("Sure, let's continue in English.")


def test_bilingual_whisper_fallback_handles_english_urdu_and_low_confidence_hindi():
    from pipecat.transcriptions.language import Language
    import numpy as np

    class FakeModel:
        def __init__(self, responses):
            self.responses = responses
            self.calls = []

        def transcribe(self, audio, *, language, hotwords=None, initial_prompt=None):
            self.calls.append(language)
            return self.responses[language]

    audio = np.zeros(1600, dtype=np.float32)
    en_model = FakeModel({
        None: ([SimpleNamespace(text="Hello, can you hear me?", no_speech_prob=0.1)],
               SimpleNamespace(language="en", language_probability=0.92)),
    })
    assert _transcribe_bilingual(en_model, audio) == ("Hello, can you hear me?", Language.EN)
    assert en_model.calls == [None]

    low_en_model = FakeModel({
        None: ([SimpleNamespace(text="Hello, mirror dishwasher.", no_speech_prob=0.1)],
               SimpleNamespace(language="en", language_probability=0.51)),
        "hi": ([SimpleNamespace(text="हेलो मेरा dishwasher चल नहीं रहा।", no_speech_prob=0.1)],
               SimpleNamespace(language="hi", language_probability=0.9)),
    })
    assert _transcribe_bilingual(low_en_model, audio) == ("हेलो मेरा dishwasher चल नहीं रहा।", Language.HI)
    assert low_en_model.calls == [None, "hi"]

    urdu_model = FakeModel({
        None: ([SimpleNamespace(text="بائی میرے واشنگ مشین", no_speech_prob=0.1)],
               SimpleNamespace(language="ur", language_probability=0.85)),
        "hi": ([SimpleNamespace(text="भाई मेरी वॉशिंग मशीन", no_speech_prob=0.1)],
               SimpleNamespace(language="hi", language_probability=0.95)),
    })
    assert _transcribe_bilingual(urdu_model, audio) == ("भाई मेरी वॉशिंग मशीन", Language.HI)


@pytest.mark.asyncio
async def test_owned_kokoro_switches_voice_per_sentence_in_hinglish(monkeypatch):
    from pipecat.frames.frames import TTSAudioRawFrame
    from pipecat.services.kokoro.tts import KokoroTTSService

    recorded = []

    async def fake_parent_run_tts(self, chunk, context_id):
        recorded.append((chunk, self._settings.voice, self._settings.language))
        yield TTSAudioRawFrame(audio=b"\x00\x00" * 240, sample_rate=24000, num_channels=1, context_id=context_id)

    monkeypatch.setattr(KokoroTTSService, "run_tts", fake_parent_run_tts)
    tts = object.__new__(OwnedKokoro)
    tts.dialogue = Dialogue(lambda value: None, language="hinglish")
    rid = tts.dialogue.begin_response("hi")
    tts._settings = SimpleNamespace(voice="hf_alpha", language="hi")
    token = _response_scope.set(rid)
    try:
        frames = [frame async for frame in tts.run_tts("Hi, I'm VoiceOps! आपके appliance में क्या issue है?", "ctx1")]
    finally:
        _response_scope.reset(token)

    assert len(frames) == 2
    assert recorded == [
        ("Hi, I'm VoiceOps!", "af_heart", "en-us"),
        ("आपके appliance में क्या issue है?", "hf_alpha", "hi"),
    ]
    assert (tts._settings.voice, tts._settings.language) == ("hf_alpha", "hi")


def test_bilingual_and_hindi_stt_avoid_hotwords_and_hallucinations(monkeypatch):
    import numpy as np
    from pipecat.transcriptions.language import Language
    from voiceops import pipeline

    class FakeModel:
        def __init__(self, responses):
            self.responses = responses
            self.calls = []

        def transcribe(self, audio, *, language, hotwords=None, initial_prompt=None,
                       condition_on_previous_text=True, word_timestamps=False):
            self.calls.append((language, hotwords, condition_on_previous_text, word_timestamps))
            key = (language, len(audio))
            if key in self.responses:
                return self.responses[key]
            return self.responses[language]

    fake_whisper = object()
    fake_kokoro = SimpleNamespace(voices={"hf_alpha": object(), "af_heart": object()})
    monkeypatch.setattr(pipeline, "_get_whisper_engine", lambda path, english: (fake_whisper, "cpu", "int8"))
    monkeypatch.setattr(pipeline, "_get_kokoro_engine", lambda english: fake_kokoro)
    for lang in ("hi", "hinglish"):
        stt, _ = pipeline.load_speech_services(lang)
        assert stt._settings.hotwords is None
        assert stt._settings.initial_prompt is None

    audio = np.zeros(3200, dtype=np.float32)
    noise_model = FakeModel({
        None: ([SimpleNamespace(text="ლლლლლლლ", no_speech_prob=0.90, avg_logprob=-0.50, compression_ratio=1.5)],
               SimpleNamespace(language="nn", language_probability=0.44)),
    })
    assert _transcribe_bilingual(noise_model, audio) == ("", Language.HI)
    assert [c[0] for c in noise_model.calls] == [None]

    loop_model = FakeModel({
        None: ([SimpleNamespace(text="Aster D100 Aster D100 Aster D100", no_speech_prob=0.1, avg_logprob=-0.4, compression_ratio=3.1)],
               SimpleNamespace(language="en", language_probability=0.80)),
        "hi": ([SimpleNamespace(text="Aster D100 Aster D100 Aster D100", no_speech_prob=0.1, avg_logprob=-0.4, compression_ratio=3.1)],
               SimpleNamespace(language="hi", language_probability=0.90)),
    })
    assert _transcribe_bilingual(loop_model, audio)[0] == ""

    mixed_model = FakeModel({
        None: ([SimpleNamespace(text="Book a slot. KAL SUBHA KILIye", no_speech_prob=0.68, avg_logprob=-0.53, compression_ratio=0.84)],
               SimpleNamespace(language="en", language_probability=0.64, all_language_probs=[("en", 0.64), ("hi", 0.30)])),
        "hi": ([SimpleNamespace(text="कल सुबह किलिये", no_speech_prob=0.68, avg_logprob=-0.43, compression_ratio=0.96)],
               SimpleNamespace(language="hi", language_probability=1.0)),
    })
    assert _transcribe_bilingual(mixed_model, audio) == ("Book a slot. KAL SUBHA KILIye", Language.HI)

    prefix_audio = np.concatenate([np.full(12800, 0.05, dtype=np.float32), np.full(16000, 0.05, dtype=np.float32)])
    prefix_model = FakeModel({
        (None, len(prefix_audio)): ([SimpleNamespace(text="से पानी निकल रहा है", no_speech_prob=0.05, avg_logprob=-0.35, compression_ratio=1.1, start=0.8)],
                                    SimpleNamespace(language="hi", language_probability=0.95)),
        ("hi", len(prefix_audio)): ([SimpleNamespace(text="से पानी निकल रहा है", no_speech_prob=0.05, avg_logprob=-0.35, compression_ratio=1.1, start=0.8)],
                                    SimpleNamespace(language="hi", language_probability=1.0)),
        ("en", int(0.8 * 16000)): ([SimpleNamespace(text="my washing machine.", no_speech_prob=0.02, avg_logprob=-0.25, compression_ratio=1.0)],
                                   SimpleNamespace(language="en", language_probability=0.98)),
        ("hi", 3200): ([SimpleNamespace(text="بائی ل", no_speech_prob=0.90, avg_logprob=-0.50, compression_ratio=1.5)],
                       SimpleNamespace(language="hi", language_probability=1.0)),
    })
    assert _transcribe_bilingual(prefix_model, prefix_audio) == ("my washing machine. से पानी निकल रहा है", Language.HI)
    assert pipeline._transcribe_hindi(prefix_model, prefix_audio) == ("my washing machine. से पानी निकल रहा है", Language.HI)
    assert pipeline._transcribe_hindi(prefix_model, audio) == ("", Language.HI)


def test_expanded_hindi_phonetic_normalization_and_hinglish_detection():
    assert normalize_identifiers("मेरे अवन और द्रायर में दिक्कत है") == "मेरे oven और dryer में दिक्कत है"
    assert normalize_identifiers("मेरा प्रिज और वाशिँ मशीन") == "मेरा refrigerator और washing machine"
    assert normalize_identifiers("दिस्पलेई पर लाइद और सरविस्टी व सलोट अवेलिबल") == "display पर light और service fee व slot available"
    assert normalize_identifiers("सरविस भी कितनी है") == "service fee कितनी है"
    assert detect_turn_language("Oven ka price?") == "hinglish"
    assert detect_turn_language("Book a slot. KAL SUBHA KILIye") == "hinglish"
    assert detect_turn_language("Dishwasher ke liye slot") == "hinglish"
    assert detect_turn_language("Aaj koi slot milega?") == "hinglish"
    assert detect_turn_language("What can I do?") == "en"
    assert detect_turn_language("My main display is blank") == "en"


@pytest.mark.asyncio
async def test_hindi_only_mode_requests_devanagari_reply_without_guessing_appliance(store, monkeypatch):
    dialogue = Dialogue(lambda value: None, language="hi")
    flow = BookingWorkflow("hi-chat", dialogue, store)
    service = BookingLLM(dialogue, flow, api_key="local")
    captured = []
    prompts = []

    async def capture(self_llm, frame, direction=None):
        captured.append(frame.text)

    async def fake_english_request(raw):
        return "Hello, how are you?"

    async def fake_completion(**kwargs):
        prompts.append(kwargs["messages"][0]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content="नमस्ते! मैं ठीक हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?", tool_calls=[]))])

    monkeypatch.setattr(OwnedLLM, "push_frame", capture)
    monkeypatch.setattr(service, "_english_request", fake_english_request)
    monkeypatch.setattr(service._client.chat.completions, "create", fake_completion)
    try:
        rid = dialogue.begin_response("नमस्ते आप कैसे हैं?")
        dialogue.finish_generation(rid)
        token = _response_scope.set(rid)
        try:
            await service._process_context(LLMContext([{"role": "system", "content": "Reply in plain spoken English, concise."}, {"role": "user", "content": "नमस्ते आप कैसे हैं?"}]))
        finally:
            _response_scope.reset(token)
    finally:
        await service._client.close()

    assert "Devanagari script" in prompts[0]
    assert "unmentioned appliances" in prompts[0]
    assert captured == ["नमस्ते! मैं ठीक हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?"]


@pytest.mark.asyncio
async def test_owned_kokoro_uses_hindi_voice_for_romanized_hinglish(monkeypatch):
    from pipecat.frames.frames import TTSAudioRawFrame
    from pipecat.services.kokoro.tts import KokoroTTSService

    recorded = []

    async def fake_parent_run_tts(self, chunk, context_id):
        recorded.append((chunk, self._settings.voice, self._settings.language))
        yield TTSAudioRawFrame(audio=b"\x00\x00" * 240, sample_rate=24000, num_channels=1, context_id=context_id)

    monkeypatch.setattr(KokoroTTSService, "run_tts", fake_parent_run_tts)
    tts = object.__new__(OwnedKokoro)
    tts.dialogue = Dialogue(lambda value: None, language="hinglish")
    rid = tts.dialogue.begin_response("mera fridge band hai")
    tts._settings = SimpleNamespace(voice="af_heart", language="en-us")
    token = _response_scope.set(rid)
    try:
        await tts.run_tts("Aapka fridge check karte hain.", "ctx2").__anext__()
    finally:
        _response_scope.reset(token)

    assert recorded == [("Aapka fridge check karte hain.", "hf_alpha", "hi")]


@pytest.mark.asyncio
async def test_single_pass_constrained_json_executes_tool_and_guards_chat(store, monkeypatch):
    import json
    dialogue = Dialogue(lambda value: None, language="hinglish")
    flow = BookingWorkflow("single-pass", dialogue, store)
    service = BookingLLM(dialogue, flow, api_key="local")
    captured = []
    llm_calls = []

    async def capture(self_llm, frame, direction=None):
        captured.append(frame.text)

    responses = iter([
        json.dumps({
            "english": "What is the service fee for my oven?",
            "intent": "lookup_service",
            "appliance": "oven",
            "area": None,
            "slot_or_booking_number": None,
            "reply": None,
        }),
        json.dumps({
            "english": "My fridge is not cooling.",
            "intent": "chat",
            "appliance": "refrigerator",
            "area": None,
            "slot_or_booking_number": None,
            "reply": "आपके refrigerator की कीमत 150 रुपये है।",
        }),
        json.dumps({
            "english": "Hello, how are you?",
            "intent": "chat",
            "appliance": None,
            "area": None,
            "slot_or_booking_number": None,
            "reply": "नमस्ते! मैं ठीक हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?",
        }),
    ])

    async def fake_create(**kwargs):
        llm_calls.append(kwargs.get("response_format"))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(responses), tool_calls=[]))])

    monkeypatch.setattr(OwnedLLM, "push_frame", capture)
    monkeypatch.setattr(service._client.chat.completions, "create", fake_create)
    try:
        for turn in ("मेरे oven का service fee कितना है?", "मेरा फ्रिज ठंडा नहीं कर रहा है", "नमस्ते आप कैसे हैं?"):
            rid = dialogue.begin_response(turn)
            dialogue.finish_generation(rid)
            token = _response_scope.set(rid)
            try:
                await service._process_context(LLMContext([{"role": "system", "content": "Reply in plain spoken English, demo."}, {"role": "user", "content": turn}]))
            finally:
                _response_scope.reset(token)
    finally:
        await service._client.close()

    # Each turn took strictly 1 LLM call using response_format JSON schema (zero second round-trips).
    assert len(llm_calls) == 3 and all(fmt and fmt["type"] == "json_schema" for fmt in llm_calls)
    assert "499 रुपये" in captured[0] and "oven" in captured[0]
    assert "150" not in captured[1]  # Unverified price in single-pass chat is blocked by safety guard
    assert captured[2] == "नमस्ते! मैं ठीक हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?"


@pytest.mark.asyncio
async def test_hindi_confirmation_prefixes_and_single_pass_select_booking(store, monkeypatch):
    import json
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.services.openai.llm import OpenAILLMService
    from voiceops.booking_agent import BookingLLM
    from voiceops.dialogue import Dialogue
    from voiceops.languages import confirmation_words
    from voiceops.response_guards import OwnedLLM, _response_scope
    from voiceops.workflow import BookingWorkflow

    assert confirmation_words("हाँ, बुकिंग पक्की करें।") == "confirm booking"
    assert confirmation_words("जी हाँ बुकिंग कन्फर्म करो") == "confirm booking"
    assert confirmation_words("हाँ लेकिन शुल्क माफ करो") != "confirm booking"
    assert confirmation_words("क्या बुकिंग पक्की करें?") == ""

    dialogue = Dialogue(lambda event: None, language="hinglish")
    flow = BookingWorkflow("single-pass-select", dialogue, store)
    slots = store.available("oven", "central")
    draft = store.propose("single-pass-select", 1, slots[0]["slot_id"], "central")
    store.confirm("single-pass-select", draft["proposal_id"], 1)
    saved = store.recent()
    assert len(saved) >= 1

    flow.saved = saved
    service = BookingLLM(dialogue, flow, api_key="test", base_url="http://127.0.0.1:9999/v1",
                         settings=OpenAILLMService.Settings(model="voiceops"))
    captured = []
    llm_calls = []

    async def capture(self, frame, direction=None):
        captured.append(frame.text)

    async def fake_create(**kwargs):
        llm_calls.append(kwargs.get("response_format"))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
            "intent": "select_booking",
            "appliance": "oven",
            "area": None,
            "slot_or_booking_number": 1,
            "change_intent": "cancel",
            "english": "Cancel my first booking.",
            "reply": None,
        }), tool_calls=[]))])

    monkeypatch.setattr(OwnedLLM, "push_frame", capture)
    monkeypatch.setattr(service._client.chat.completions, "create", fake_create)
    try:
        turn = "मेरी पहली बुकिंग रद्द कर दो"
        rid = dialogue.begin_response(turn)
        dialogue.finish_generation(rid)
        token = _response_scope.set(rid)
        try:
            await service._process_context(LLMContext([{"role": "system", "content": "Reply in plain spoken English, demo."}, {"role": "user", "content": turn}]))
        finally:
            _response_scope.reset(token)
    finally:
        await service._client.close()

    assert len(llm_calls) == 1
    assert flow.pending is not None and flow.pending["kind"] == "cancel"
    assert captured and "cancel" in captured[0].lower()
