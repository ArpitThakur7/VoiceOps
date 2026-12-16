import { fetchJson, readJsonResponse } from "./http";
import { trackOperation } from "./recovery";

export type Slot = {
  slot_id: string;
  starts_at: string;
  service: string;
  appliance: string;
  fee_paise: number;
  currency: string;
  duration_minutes: number;
  policy: string;
};
export type Proposal = Slot & {
  case_id?: string;
  brief?: ManualSupportSummary;
  proposal_id: string;
  revision: number;
  expires_at: string;
  area: string;
  kind: "book" | "cancel" | "reschedule";
  previous_starts_at?: string;
};
export type Receipt = Slot & {
  booking_id: string;
  proposal_id: string;
  confirmed_at: string;
  area: string;
  status: "active" | "cancelled";
  action: "book" | "cancel" | "reschedule";
  booking_revision: number;
  updated_at: string;
};
export type Operation = {
  id: string;
  kind?: "book" | "cancel" | "reschedule";
  status: "pending" | "succeeded" | "failed" | "unknown" | "not_recorded";
  attempts?: number;
  result?: Receipt | null;
  error_message?: string | null;
  accepted_at?: string;
};
export type BookingState = {
  handoff?: string | null;
  agent_paused?: boolean;
  version: number;
  area: string;
  slots: Slot[];
  proposal: Proposal | null;
  receipt: Receipt | null;
  saved: Receipt[];
  selected_booking: Receipt | null;
  mode: "book" | "cancel" | "reschedule";
  operation: Operation | null;
};
export type ManualSource = {
  passage_id: string;
  model_id: string;
  revision: string;
  page: number;
  section: string;
  title: string;
  checksum: string;
  step_id: string;
  step_text: string;
  okf_path?: string;
};

export type ManualSupportSummary = {
  model_id: string | null;
  question: string;
  status: string;
  sources: ManualSource[];
  offered: ManualSource[];
  attempted: ManualSource[];
  skipped: ManualSource[];
  resolved: ManualSource[];
  previous_cases?: ManualSupportSummary[];
};

export type VoiceEvent = {
  session_id?: string;
  type: string;
  event: string;
  text?: string;
  message?: string;
  elapsed_ms?: number;
  sequence?: number;
  turn_id?: number;
  response_id?: number;
  revision?: number;
  interruptions?: number;
  appliance?: string | null;
  name?: string;
  value_ms?: number;
  booking?: BookingState;
  outcome?: string;
  sources?: ManualSource[];
};

export type BookingActionResult = Partial<BookingState> & {
  message?: string;
  session_id?: string;
  receipt?: Receipt | null;
  operation?: Operation | null;
};

export class VoiceConnection {
  private peer?: RTCPeerConnection;
  private stream?: MediaStream;
  private sessionId?: string;
  private closed = false;
  private paused = false;
  private audio = new Audio();
  private interrupted = new Set<number>();
  private latestResponse?: number;
  private lastSequence = 0;
  private receiverProbe?: number;
  private probingResponse?: number;
  private bookingPoll?: number;
  private onPageHide = () => {
    void this.close();
  };

  constructor(
    private onEvent: (event: VoiceEvent) => void,
    private onStream: (stream: MediaStream) => void,
    private onRemoteStream?: (stream: MediaStream | null) => void,
  ) {
    this.audio.autoplay = true;
  }

  async connect(language = "en", deviceId?: string) {
    window.addEventListener("pagehide", this.onPageHide);
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        ...(deviceId ? { deviceId: { ideal: deviceId } } : {}),
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });
    if (this.closed) {
      this.stream.getTracks().forEach((track) => track.stop());
      return;
    }
    this.onStream(this.stream);
    const peer = (this.peer = new RTCPeerConnection({ iceServers: [] }));
    this.stream
      .getTracks()
      .forEach((track) => peer.addTrack(track, this.stream!));
    peer.ontrack = (event) => {
      const remote = event.streams[0] ?? new MediaStream([event.track]);
      this.audio.srcObject = remote;
      this.onRemoteStream?.(remote);
      void this.audio.play().catch(() =>
        this.onEvent({
          type: "voiceops",
          event: "playback_blocked",
          message: "Click Enable audio to hear the agent.",
        }),
      );
    };
    peer.onconnectionstatechange = () => {
      if (
        peer.connectionState === "failed" ||
        peer.connectionState === "disconnected" ||
        peer.connectionState === "closed"
      ) {
        this.onEvent({
          type: "voiceops",
          event: "connection_lost",
          message: "Connection ended. Start a new conversation to reconnect.",
        });
      }
    };
    const channel = peer.createDataChannel("voiceops");
    channel.onmessage = (event) => {
      try {
        const value = JSON.parse(event.data);
        if (this.closed || value.type !== "voiceops") return;
        if (typeof value.sequence === "number") {
          if (value.sequence <= this.lastSequence) return;
          this.lastSequence = value.sequence;
        }
        if (value.event === "response_started")
          this.latestResponse = value.response_id;
        if (value.event === "response_interrupted") {
          this.interrupted.add(value.response_id);
          this.audio.muted = true;
        }
        if (
          value.event === "bot_started" &&
          value.response_id === this.latestResponse &&
          !this.paused &&
          !this.interrupted.has(value.response_id)
        )
          this.audio.muted = false;
        if (value.event === "bot_started" && value.turn_id > 0) this.observeReceiver(value.response_id);
        if (["bot_stopped", "response_interrupted", "agent_paused"].includes(value.event)) {
          if (value.response_id === this.probingResponse || value.event === "agent_paused") {
            this.probingResponse = undefined;
            window.clearTimeout(this.receiverProbe);
          }
        }
        this.onEvent(value);
      } catch {
        /* Ignore transport messages. */
      }
    };
    await peer.setLocalDescription(await peer.createOffer());
    if (peer.iceGatheringState !== "complete") {
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(done, 5000);
        let settle = 0;
        function done() {
          window.clearTimeout(timer);
          window.clearTimeout(settle);
          peer.removeEventListener("icegatheringstatechange", check);
          peer.removeEventListener("icecandidate", onCandidate);
          resolve();
        }
        function check() {
          if (peer.iceGatheringState === "complete") done();
        }
        function onCandidate(event: RTCPeerConnectionIceEvent) {
          if (!event.candidate) { done(); return; }
          if (event.candidate.type === "host" && !settle) {
            settle = window.setTimeout(done, 150);
          }
        }
        peer.addEventListener("icegatheringstatechange", check);
        peer.addEventListener("icecandidate", onCandidate);
      });
    }
    if (this.closed) return;
    // Keep the offer request alive during model initialization. If cancelled meanwhile,
    // consume its answer and explicitly release the allocated server session.
    const answer = await fetchJson<{ sdp: string; type: RTCSdpType; session_id: string }>("/api/offer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sdp: peer.localDescription?.sdp, type: "offer", language }),
      signal: AbortSignal.timeout(120_000),
    }, "Could not start the voice session.");
    this.sessionId = answer.session_id;
    if (this.closed) {
      await this.close();
      return;
    }
    await peer.setRemoteDescription({ sdp: answer.sdp, type: answer.type });
    if (this.closed) return;
    this.bookingPoll = window.setInterval(() => void this.syncBooking().catch(() => {}), 4000);
    if (peer.connectionState !== "connected" && !this.closed) {
      await new Promise<void>((resolve, reject) => {
        const cleanup = () => {
          window.clearTimeout(timer);
          peer.removeEventListener("connectionstatechange", check);
        };
        const check = () => {
          if (this.closed || peer.connectionState === "connected") {
            cleanup();
            resolve();
          } else if (["failed", "closed"].includes(peer.connectionState)) {
            cleanup();
            reject(
              new Error("The voice connection ended before it was ready."),
            );
          }
        };
        const timer = window.setTimeout(() => {
          cleanup();
          reject(
            new Error(
              "Voice connection timed out. End the session and try again.",
            ),
          );
        }, 15_000);
        peer.addEventListener("connectionstatechange", check);
        check();
      });
    }
  }

  private observeReceiver(responseId: number) {
    window.clearTimeout(this.receiverProbe);
    const receiver = this.peer?.getReceivers().find(r => r.track.kind === "audio");
    if (!receiver || !this.sessionId) return;
    this.probingResponse = responseId;
    const started = performance.now();
    const current = () => !this.closed && !this.paused && this.probingResponse === responseId &&
      this.latestResponse === responseId && !this.interrupted.has(responseId) && performance.now() - started < 5000;
    let previousEnergy: number | undefined;
    const probe = async () => {
      if (!current()) return;
      let audible = receiver.getSynchronizationSources().some(source =>
        source.timestamp >= started && (source.audioLevel ?? 0) > .004);
      if (!audible) {
        try {
          const stats = await receiver.getStats();
          stats.forEach(report => {
            if (report.type !== "inbound-rtp" || typeof report.totalAudioEnergy !== "number") return;
            audible = previousEnergy !== undefined && report.totalAudioEnergy > previousEnergy + .000001;
            previousEnergy = report.totalAudioEnergy;
          });
        } catch { /* Some receivers only expose synchronization sources. */ }
      }
      if (!current()) return;
      if (audible) {
        void fetch(`/api/sessions/${this.sessionId}/receiver-audio/${responseId}`, {method:"POST"}).catch(() => {});
      } else this.receiverProbe = window.setTimeout(probe, 40);
    };
    void probe();
  }

  mute(muted: boolean) {
    this.stream?.getAudioTracks().forEach((track) => (track.enabled = !muted && !this.paused));
  }
  pauseForOperator() {
    this.paused = true;
    this.audio.muted = true;
    this.mute(true);
  }
  async enableAudio() {
    await this.audio.play();
  }

  async syncBooking() {
    if (this.closed || !this.sessionId) return;
    const response = await fetch(`/api/sessions/${this.sessionId}/booking`, { signal: AbortSignal.timeout(5000) });
    if (!response.ok || !(response.headers.get("content-type") || "").includes("json")) return;
    const booking = await response.json();
    if (!this.closed) this.onEvent({ type: "voiceops", event: "booking_sync", booking });
  }

  async bookingAction(action: "tools" | "confirm" | "changes" | "handoff", body: unknown): Promise<BookingActionResult> {
    if (this.closed || !this.sessionId) throw new Error("Start a conversation first.");
    if (action === "confirm") trackOperation((body as { proposal_id: string }).proposal_id);
    let response: Response;
    try {
      response = await fetch(`/api/sessions/${this.sessionId}/${action}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body), signal: AbortSignal.timeout(15_000),
      });
    } catch (failure) {
      if (action === "confirm") throw new Error("The response was interrupted. Check confirmation status before retrying.");
      throw failure;
    }
    await this.syncBooking().catch(() => {});
    return readJsonResponse<BookingActionResult>(response, "The booking action failed.");
  }

  async readLabel(file: File): Promise<{ model_id: string | null; error_code: string | null }> {
    if (this.closed || !this.sessionId) throw new Error("Start a conversation first.");
    return fetchJson(`/api/sessions/${this.sessionId}/label`, {
      method: "POST", body: file, signal: AbortSignal.timeout(30000),
    }, "Could not read the label.");
  }

  async resumeCase(id: string): Promise<string> {
    if (this.closed || !this.sessionId) throw new Error("Start a conversation first.");
    const result = await fetchJson<{ message: string }>(
      `/api/sessions/${this.sessionId}/cases/${encodeURIComponent(id)}/resume`,
      { method: "POST" },
      "Could not resume this case.",
    );
    return result.message;
  }

  async close() {
    this.closed = true;
    window.clearTimeout(this.receiverProbe);
    window.clearInterval(this.bookingPoll);
    window.removeEventListener("pagehide", this.onPageHide);
    this.stream?.getTracks().forEach((track) => track.stop());
    if (this.peer) this.peer.onconnectionstatechange = null;
    this.peer?.close();
    this.audio.pause();
    this.audio.srcObject = null;
    if (this.sessionId) {
      const sessionId = this.sessionId;
      this.sessionId = undefined;
      await fetch(`/api/sessions/${sessionId}`, {
        method: "DELETE",
        keepalive: true,
        signal: AbortSignal.timeout(5000),
      }).catch(() => {});
    }
  }
}
