# Model and runtime sources

These are the tested, pinned components for the first implementation. Model names alone are
not a claim that a model is universally best or the latest release for every task. Selection
prioritizes local operation within this laptop's memory and VRAM budget.

| Component | Source and selected version | Role |
| --- | --- | --- |
| Pipecat | [pipecat-ai](https://github.com/pipecat-ai/pipecat), 1.17.0 | Audio frame pipeline and WebRTC |
| faster-whisper | [SYSTRAN](https://github.com/SYSTRAN/faster-whisper), Python version in requirements.lock | CPU int8 transcription |
| Whisper small.en | [model repository](https://huggingface.co/Systran/faster-whisper-small.en), revision d1d751a5f8271d482d14ca55d9e2deeebbae577f | English speech recognition |
| Whisper small multilingual | [pinned model repository](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) | Hindi and mixed Hindi-English speech recognition on CPU |
| Qwen3 4B | [official GGUF repository](https://huggingface.co/Qwen/Qwen3-4B-GGUF), Q4_K_M, revision bc640142c66e1fdd12af0bd68f40445458f3869b | Local conversation generation |
| llama.cpp | [official releases](https://github.com/ggml-org/llama.cpp/releases/tag/b12921), b12921 Windows CUDA 12.4 | GPU inference server |
| Kokoro 82M | [model card](https://huggingface.co/hexgrad/Kokoro-82M), v1.0 | Local synthesis with af_heart for English and hf_alpha for Hindi and Hinglish |
| Kokoro ONNX | [official conversion release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) | Local ONNX weights and voices |
| Silero VAD | [upstream project](https://github.com/snakers4/silero-vad), model bundled by Pipecat | Voice activity detection |

Qwen and Kokoro model cards identify their weights as Apache-2.0. faster-whisper is MIT
licensed. Other bundled components retain their own upstream licenses; this repository does
not redistribute model weights or runtime binaries. Review the linked upstream notices when
distributing a packaged application.

`scripts/setup_models.py` pins upstream revisions and verifies SHA-256 for Qwen, Kokoro assets,
and llama.cpp archives. Hugging Face handles Whisper snapshot acquisition. Python packages
are pinned in `requirements.lock`; JavaScript packages use `apps/web/package-lock.json`.

No usage-metered model service is configured. Local hardware, storage, electricity, and
internet downloads are still required. GitHub repository hosting is separate from inference;
this phase does not provision cloud infrastructure or paid deployment resources.
