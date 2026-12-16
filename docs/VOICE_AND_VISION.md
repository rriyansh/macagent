# Mac Agent: terminal voice and vision

Run on your Mac. The terminal mode starts no web server and exposes no port.
Model replies only answer and provide guidance. If you want to send a local
input directly, use the separate [supervised mouse and keyboard commands](MOUSE_AND_KEYBOARD.md). The separate phone companion
and the optional browser desk remain available.

[OpenAI Skydive](https://openai.com/index/meet-skydive/) combines continuous
screen video, streaming audio, and a separate cursor that can perform actions.
This implementation uses short local recordings and one selected still image
per vision question. It deliberately does not reproduce background listening,
continuous screen streaming, or mouse and keyboard automation.

## 1. Install

Requires Git and Python 3.12. For microphone input, install
[FFmpeg](https://ffmpeg.org/ffmpeg-devices.html#avfoundation) and
[whisper.cpp](https://github.com/ggml-org/whisper.cpp). Text and screen
questions work without those two dependencies.

```sh
brew install python@3.12 ffmpeg
"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
brew install whisper.cpp
```

On Intel, check the [Homebrew formula](https://formulae.brew.sh/formula/whisper.cpp)
for your macOS version. If no Intel bottle is available, build the
[CPU version from source](https://github.com/ggml-org/whisper.cpp#quick-start)
with `cmake -B build -DGGML_METAL=OFF` and put the resulting `build/bin`
on your PATH. You don't need an NVIDIA GPU in your Mac for hosted inference.

Download the [multilingual base model](https://huggingface.co/ggerganov/whisper.cpp/blob/fb5ed9369c26eaf08392504d8446da431e0fffb9/ggml-base.bin)
into your own Models folder. Keep the model out of Git.

```sh
mkdir -p "$HOME/Models"
curl -fL 'https://huggingface.co/ggerganov/whisper.cpp/resolve/fb5ed9369c26eaf08392504d8446da431e0fffb9/ggml-base.bin' \
  -o "$HOME/Models/ggml-base.bin"
shasum -a 256 "$HOME/Models/ggml-base.bin"
# Expected: 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
```

## 2. Pick a provider

In a fresh checkout, create the ignored `.env` file with
`(umask 077; cp -i .env.example .env)` only if it does not exist. Add credentials
using a local text editor. Don't paste them into chat, commands, screenshots,
or commits. No desktop APP_TOKEN is required for terminal mode.

| `VOICE_PROVIDER` | Model and data path |
| --- | --- |
| `kilo` (default) | Set `KILO_API_KEY`. Uses only [Kilo's NVIDIA Nemotron 3.5 Super VL free model](https://kilo.ai/models/nvidia-nemotron-3-5-super-vl-free). A [gateway API key](https://kilo.ai/docs/gateway/authentication) is needed for this standalone client. Quotas and access can change; no paid fallback. |
| `nvidia` | Set `NVIDIA_API_KEY`. Explicit direct [NVIDIA NIM Nemotron 3 Nano Omni route](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning/apireference), subject to your NVIDIA account's trial limits and terms. |
| `local` | Private path via [Ollama's OpenAI-compatible endpoint](https://docs.ollama.com/api/openai-compatibility) on loopback only. Start Ollama, then `ollama pull qwen3-vl:2b`. No cloud key. Actual speed depends on your Mac. |

Use hosted trial routes **only for public or synthetic data**, never personal
or confidential information, credentials, or other people's messages. Read
[Kilo's NVIDIA trial notes](https://kilo.ai/docs/gateway/models-and-providers).
For sensitive tasks choose local before opening the session. A refused or
rate-limited request stops there. It doesn't retry, redirect, or switch routes.

## 3. Run

```sh
./run.sh voice
```

- Type a question and press Enter, or enter `/voice` for an eight-second
  microphone capture. Audio is transcribed locally, and only an explicitly
  approved transcript goes to the selected model. `VOICE_LANGUAGE=en` or
  `VOICE_LANGUAGE=hi` can help if automatic language detection is unreliable.
- Enter `/guide` with a typed instruction, or `/guide-voice` to record one, for a [reviewed local action](MOUSE_AND_KEYBOARD.md#guide-a-single-action-with-voice-or-text). A proposal does not execute until you confirm.
- Enter `/screen`, type a question, and drag around a non-sensitive area.
  Esc cancels. To a hosted route, the selected JPEG and question are sent
  only after you type `SEND`. This is one snapshot, not a live video feed.
  The app deletes temporary media at the end of the turn. Normal terminal
  scrollback can still contain the transcript and answers.
- Replies play through the Mac's built-in speech output. Use
  `VOICE_SPEAK=false` for silent mode. Enter `/quit` or press Ctrl+C to exit.
- macOS may ask for permission to use the microphone or capture the screen.
  Grant only the requested permission to the Terminal app you're using.
  No Accessibility permission is needed for this workflow.

**Verify on your Mac:** Try a typed question, record a short voice question,
deny the transcript send once, then try again and listen for a reply. Next,
capture a sample window, decline once, then test with a non-sensitive image.
The CLI reports wall time for each submitted turn, not an inference speed
guarantee. Don't benchmark with private screen contents or speech.
