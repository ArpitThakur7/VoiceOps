export type VoiceEvent = {
  type: string;
  event: string;
  text?: string;
  message?: string;
  elapsed_ms?: number;
};

export class VoiceConnection {
  private peer?: RTCPeerConnection;
  private stream?: MediaStream;
  private sessionId?: string;
  private closed = false;
  private audio = new Audio();

  constructor(
    private onEvent: (event: VoiceEvent) => void,
    private onStream: (stream: MediaStream) => void,
  ) {
    this.audio.autoplay = true;
  }

  async connect() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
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
      this.audio.srcObject = event.streams[0] ?? new MediaStream([event.track]);
      void this.audio
        .play()
        .catch(() =>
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
        peer.connectionState === "disconnected"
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
        if (value.type === "voiceops") this.onEvent(value);
      } catch {
        /* Ignore transport messages. */
      }
    };
    await peer.setLocalDescription(await peer.createOffer());
    if (peer.iceGatheringState !== "complete") {
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(done, 5000);
        function done() {
          window.clearTimeout(timer);
          peer.removeEventListener("icegatheringstatechange", check);
          resolve();
        }
        function check() {
          if (peer.iceGatheringState === "complete") done();
        }
        peer.addEventListener("icegatheringstatechange", check);
      });
    }
    if (this.closed) return;
    // Keep the offer request alive during model initialization. If cancelled meanwhile,
    // consume its answer and explicitly release the allocated server session.
    const response = await fetch("/api/offer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sdp: peer.localDescription?.sdp, type: "offer" }),
      signal: AbortSignal.timeout(120_000),
    });
    const answer = await response.json();
    if (!response.ok)
      throw new Error(answer.detail ?? "Could not start the voice session.");
    this.sessionId = answer.session_id;
    if (this.closed) {
      await this.close();
      return;
    }
    await peer.setRemoteDescription({ sdp: answer.sdp, type: answer.type });
  }

  mute(muted: boolean) {
    this.stream?.getAudioTracks().forEach((track) => (track.enabled = !muted));
  }
  async enableAudio() {
    await this.audio.play();
  }

  async close() {
    this.closed = true;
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
      }).catch(() => {});
    }
  }
}
