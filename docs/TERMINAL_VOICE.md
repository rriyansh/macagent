# Local terminal voice replies

Mac Agent's terminal dictation prints a transcript by default. To get a short
answer from the local Ollama model, add `--ask-local`. Add `--speak` to read
that answer aloud with macOS speech. Each invocation records one utterance;
it does not listen continuously or run the answer as an instruction.

Use an interactive terminal on macOS with FFmpeg (AVFoundation),
whisper.cpp, an existing multilingual Whisper model file, and Terminal
microphone permission. For answers, install `qwen3:4b` once with
`ollama pull qwen3:4b`. Keep Ollama listening only on `127.0.0.1:11434`;
disable cloud features on the server following the
[Ollama FAQ](https://github.com/ollama/ollama/blob/main/docs/faq.mdx)
before sending private text.

```sh
python3 -m app.terminal_voice --listen --model "$HOME/Models/ggml-base.bin" --ask-local --speak
```

Only the transcript reaches the fixed loopback address. No screenshots,
audio files, API credentials, or remote provider fallback are sent by the
client. Omit both flags for dictation alone. Text may remain in terminal
scrollback and spoken answers can be heard nearby. `Ctrl+C` cancels the
command. The automated tests use a fake microphone pipeline, mocked Ollama
and mocked macOS speech; they do not verify physical audio.
