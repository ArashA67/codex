# Extensa Qwen desktop for Windows

Double-click **Start Qwen.cmd** to open a native Codex chat window. Select a working folder, start a chat and choose **Extensa Qwen4 35B** if the window asks for a model.

The launcher uses your existing Windows Extensa build, Qwen4 abliterated weights, DFlash2 draft weights and x64 Codex 0.174.0 runtime. The default installation folder is `D:\LocalAI\Extensa`. Set `EXTENSA_HOME` when using another location. The files expected under that folder are:

```text
source/build/windows/extensa.exe
models/qwen4-abliterated/
models/dflash2/
codex-runtime/bin/codex.exe
```

The Windows launcher uses Python 3.9 or newer with Tk. On first launch it downloads [Codex GUI 0.4.0](https://github.com/allquixotic/codex-gui/releases/tag/v0.4.0) and [codex-shim 0.6.6](https://github.com/pige0n-ai/codex-shim/releases/tag/v0.6.6), about 163 MB together, and checks their SHA-256 hashes. Models, chat history and runtime files stay on the installation drive.

The GUI connects to the separate [Codex 0.174.0 app-server](https://github.com/openai/codex/releases/tag/rust-v0.174.0). The bridge converts Responses requests into Chat Completions requests for Extensa. All three services bind to loopback. Codex uses a separate home at `extensa-desktop/codex-home`, a workspace-write sandbox and on-request approvals. The launcher reuses a matching 131,072-token Extensa server at port 8087 or starts the installed engine. Closing the GUI stops the processes the launcher started. Startup errors appear in a dialog with the location of `extensa-desktop/launch.log`.

### Windows smoke test

`smoke.py` uses a mock local inference server with a unique reply per run. It checks the requested model, streaming, the exported GUI transcript, a screenshot and the Codex session journal. The GitHub Actions workflow runs this test on Windows x64. Testing real inference speed and VRAM usage requires the target GPU.

### Using Bionic with the same engine

Bionic 1.2.1 or later offers experimental external API models. Select its Chat Completions mode and configure `http://127.0.0.1:8087/v1`, model ID `qwen4-abliterated`, context length `131072` and a reply limit such as `4096`. Use `local` if the form requests an API key. The engine must stay running during the session. [Bionic release notes](https://lmstudio.ai/changelog/bionic-v1.2.1)
