# VoiceOps

A local voice agent for service operations. Phase one connects a browser microphone to
speech recognition, a local language model, and synthesized speech over WebRTC.

## Stack

- React and TypeScript browser client
- FastAPI and Pipecat 1.17.0
- faster-whisper small.en on CPU
- Qwen3-4B Q4_K_M through llama.cpp on the NVIDIA GPU
- Kokoro ONNX speech synthesis on CPU
- Silero voice activity detection

The first phase supports one active English conversation. Later phases add booking tools,
transaction recovery, policy retrieval, session replay, and evaluation. Dependencies and model
assets run locally. Initial setup needs internet access to download them.

## Development status

See [progress](docs/progress.md) for verified milestones and [architecture](docs/architecture.md)
for the implementation boundaries. Launch instructions are added with the speech-loop section.
