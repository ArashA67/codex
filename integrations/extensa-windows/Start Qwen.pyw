"""Double-click to run Extensa Qwen in a native Codex window. Python 3.9+ on Windows."""
import ctypes
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import msvcrt
import os
from pathlib import Path
import queue
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile

MODEL = "qwen4-abliterated"
CONTEXT = 131072
LOCAL = "127.0.0.1"
GUI_URL = "https://github.com/allquixotic/codex-gui/releases/download/v0.4.0/codex-gui-0.4.0-windows-x64.zip"
GUI_HASH = "7a120a888da0d0ef54c12164041aa4d4afb67d65a8c0649c1fb4004f9e2ada46"
SHIM_URL = "https://github.com/pige0n-ai/codex-shim/releases/download/v0.6.6/codex-shim-v0.6.6-x86_64-pc-windows-msvc.exe"
SHIM_HASH = "409568aff76894490670d3bd5a88c57a319aa41185e188bda1022d79e734b1ab"
CODEX_URL = "https://github.com/openai/codex/releases/download/rust-v0.174.0/codex-package-x86_64-pc-windows-msvc.tar.gz"
CODEX_HASH = "046e192bf216ee99937a2fbfec376446a1aa3fc4983099e5f7b2f037c76b7bee"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def download(url, checksum, path):
    if path.is_file() and digest(path) == checksum:
        return
    part = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=90) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
        if digest(part) != checksum:
            raise RuntimeError("The download failed its SHA-256 check: " + path.name)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def codex_runtime(root, state, progress):
    installed = root / "codex-runtime" / "bin" / "codex.exe"
    if installed.is_file():
        return installed

    runtime = state / "codex-0.174.0"
    if not runtime.is_dir():
        progress("Downloading the Codex runtime (198 MB on first use)...")
        with tempfile.TemporaryDirectory(dir=state) as temporary:
            temporary = Path(temporary)
            archive = temporary / "codex.tar.gz"
            download(CODEX_URL, CODEX_HASH, archive)
            staged = temporary / "runtime"
            staged.mkdir()
            with tarfile.open(archive, "r|gz") as files:
                for entry in files:
                    if entry.isdir():
                        continue
                    target = (staged / entry.name).resolve()
                    if not entry.isfile() or not target.is_relative_to(staged):
                        raise RuntimeError("Unexpected entry in the Windows Codex package.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with files.extractfile(entry) as source, target.open("xb") as out:
                        shutil.copyfileobj(source, out)
            if len(list(staged.rglob("codex.exe"))) != 1:
                raise RuntimeError("The downloaded package is missing the Codex application.")
            staged.rename(runtime)
    binary, = runtime.rglob("codex.exe")
    return binary


def get_json(port, route):
    with HTTP.open(f"http://{LOCAL}:{port}{route}", timeout=3) as response:
        return json.load(response)


def port_open(port):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((LOCAL, port)) == 0


def free_port():
    with socket.socket() as sock:
        sock.bind((LOCAL, 0))
        return sock.getsockname()[1]


def check_engine():
    health = get_json(8087, "/health")
    if health.get("status") != "ok" or health.get("model") != MODEL or health.get("max_ctx") != CONTEXT:
        raise RuntimeError("Port 8087 has a different server or context. Close that server or restart it with the Qwen 128K preset.")
    return True


def wait_for(process, check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{Path(process.args[0]).name} exited with code {process.returncode}.")
        try:
            if check():
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.4)
    raise RuntimeError(f"{Path(process.args[0]).name} did not become ready in {seconds} seconds.")


def start(args, env, log, owned, cwd):
    process = subprocess.Popen([str(arg) for arg in args], env=env, stdout=log,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, cwd=cwd)
    owned.append(process)
    return process


def run(root, progress, smoke):
    state = root / "extensa-desktop"
    state.mkdir(parents=True, exist_ok=True)
    lock = (state / "instance.lock").open("a+b")
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lock.close()
        raise RuntimeError("An Extensa desktop session is already starting or running.")
    owned = []
    try:
        with (state / "launch.log").open("w", encoding="utf-8") as log:
            try:
                launch(root, state, progress, smoke, owned, log)
            except Exception as error:
                print(f"Startup failed: {error}", file=log)
                raise
    finally:
        for child in reversed(owned):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        lock.close()


def responses_endpoint(bridge_port):
    """Adapt the optional encrypted reasoning include that Codex 0.174 always sends."""
    class Handler(BaseHTTPRequestHandler):
        def forward(self):
            if not self.path.startswith("/v1/") or self.headers.get("Transfer-Encoding"):
                self.send_error(400, "Expected a local v1 request with a known length")
                return
            body = None
            try:
                if self.command == "POST":
                    length = int(self.headers["Content-Length"])
                    if length < 0:
                        raise ValueError("invalid length")
                    body = self.rfile.read(length)
                    if self.path.split("?", 1)[0] == "/v1/responses":
                        payload = json.loads(body)
                        includes = payload.get("include")
                        if isinstance(includes, list) and "reasoning.encrypted_content" in includes:
                            payload["include"] = [item for item in includes if item != "reasoning.encrypted_content"]
                            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except (TypeError, ValueError, UnicodeError):
                self.send_error(400, "Invalid Responses request")
                return
            upstream = http.client.HTTPConnection(LOCAL, bridge_port, timeout=600)
            sent_headers = False
            try:
                headers = {key: self.headers[key] for key in ("Content-Type", "Accept") if key in self.headers}
                upstream.request(self.command, self.path, body=body, headers=headers)
                with upstream.getresponse() as reply:
                    self.send_response(reply.status, reply.reason)
                    for key, value in reply.getheaders():
                        if key.lower() in ("content-type", "content-length", "cache-control", "retry-after", "x-request-id"):
                            self.send_header(key, value)
                    self.send_header("Connection", "close")
                    self.end_headers()
                    sent_headers = True
                    while True:
                        chunk = reply.read1(64 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, http.client.HTTPException):
                if not sent_headers:
                    self.send_error(502, "The local API bridge could not complete the request")
            finally:
                self.close_connection = True
                upstream.close()

        do_GET = do_POST = forward

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer((LOCAL, 0), Handler)


def launch(root, state, progress, smoke, owned, log):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("CODEX_SHIM_")}
    for key in ("EXTENSA_LOCAL_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY"):
        env.pop(key, None)
    if getattr(sys, "frozen", False):
        # Keep the bundled Python DLLs and Tcl paths out of external applications.
        if not ctypes.windll.kernel32.SetDllDirectoryW(None):
            raise ctypes.WinError()
        env.pop("TCL_LIBRARY", None)
        env.pop("TK_LIBRARY", None)
    home = state / "codex-home"
    home.mkdir(exist_ok=True)
    env.update(CODEX_HOME=str(home), EXTENSA_CPU_THREADS="8")
    working = state / "workspace"
    working.mkdir(exist_ok=True)

    progress("Checking the Qwen 128K inference server...")
    if port_open(8087):
        check_engine()
    else:
        source = root / "source"
        engine = source / "build" / "windows" / "extensa.exe"
        target, draft = root / "models" / MODEL, root / "models" / "dflash2"
        if not (engine.is_file() and target.is_dir() and draft.is_dir()):
            raise RuntimeError(f"The Windows Extensa installation and model folders are required under {root}")
        process = start([engine, "serve", target, "--dflash", draft, "--host", LOCAL,
                         "--port", "8087", "--model-name", MODEL, "--ctx", str(CONTEXT),
                         "--vram-headroom", "512", "--effort", "off"], env, log, owned, source)
        wait_for(process, check_engine, 180)

    codex = codex_runtime(root, state, progress)
    progress("Preparing the Windows GUI and API bridge (first launch downloads about 163 MB)...")
    shim = state / "codex-shim-0.6.6.exe"
    archive = state / "codex-gui-0.4.0.zip"
    download(SHIM_URL, SHIM_HASH, shim)
    download(GUI_URL, GUI_HASH, archive)
    gui_dir = state / "gui-0.4.0"
    if not gui_dir.is_dir():
        with tempfile.TemporaryDirectory(dir=state) as temp:
            staged = Path(temp) / "gui"
            with zipfile.ZipFile(archive) as z:
                z.extractall(staged)
            if len(list(staged.rglob("codex-gui.exe"))) != 1:
                raise RuntimeError("Unexpected layout in the Windows GUI package.")
            staged.rename(gui_dir)
    gui, = gui_dir.rglob("codex-gui.exe")
    progress("Connecting Codex to local Qwen...")
    port = free_port()
    config = state / "extensa.yaml"
    config.write_text(f"""server:
  listen: "{LOCAL}:{port}"
provider:
  profile_config:
    profile: generic-chat
upstream:
  base_url: "http://{LOCAL}:8087/v1"
  chat_path: /chat/completions
  api_key_env: EXTENSA_LOCAL_API_KEY
  requires_openai_auth: false
models:
  default: {MODEL}
  catalog:
    - slug: {MODEL}
      display_name: Extensa Qwen4 35B
      context_window: {CONTEXT}
      vision: false
      tool_calling: true
      reasoning_levels: []
      apply_patch_tool_type: freeform
""", encoding="utf-8")
    for command in ("validate", "integrate"):
        subprocess.run([shim, "--config", config, command], env=env, cwd=state, stdout=log,
                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, check=True,
                       timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    bridge = start([shim, "--config", config], env, log, owned, state)
    def catalog_ready():
        catalog = get_json(port, "/v1/models")
        return any(m.get("slug") == MODEL and m.get("context_window") == CONTEXT
                   for m in catalog.get("models", []))
    wait_for(bridge, catalog_ready, 30)
    with responses_endpoint(port) as endpoint:
        threading.Thread(target=endpoint.serve_forever, daemon=True).start()
        base_url = f"http://{LOCAL}:{endpoint.server_port}/v1"
        try:
            app_port = free_port()
            address = f"ws://{LOCAL}:{app_port}"
            server = start([codex, "-c", 'approval_policy="on-request"', "-c",
                            'sandbox_mode="workspace-write"', "-c", f'model_providers.codex_shim.base_url="{base_url}"',
                            "app-server", "--listen", address],
                           env, log, owned, working)
            wait_for(server, lambda: port_open(app_port), 40)
            progress("Opening the Qwen desktop window...")
            args = [gui, "--remote", address]
            if smoke:
                args.extend(["--renderer", "software"])
            window = start(args, env, log, owned, working)
            progress(None)
            result = window.wait()
            if result:
                raise RuntimeError(f"The desktop window exited with code {result}.")
        finally:
            endpoint.shutdown()


def main():
    root = Path(os.environ.get("EXTENSA_HOME", r"D:\LocalAI\Extensa")).resolve()
    smoke = "--smoke" in sys.argv or os.environ.get("EXTENSA_DESKTOP_SMOKE") == "1"
    import tkinter as tk
    from tkinter import messagebox
    window = tk.Tk()
    window.title("Extensa Qwen")
    window.resizable(False, False)
    status = tk.StringVar(value="Starting local Qwen...")
    tk.Label(window, textvariable=status, padx=24, pady=20, wraplength=400).pack()
    mailbox = queue.Queue()
    failure = None

    def work():
        try:
            run(root, mailbox.put, smoke)
        except Exception as exc:
            mailbox.put(exc)
        finally:
            mailbox.put(False)
    def update():
        nonlocal failure
        while not mailbox.empty():
            notice = mailbox.get()
            if notice is False:
                window.destroy()
                return
            if isinstance(notice, Exception):
                failure = notice
                if not smoke:
                    window.deiconify()
                    messagebox.showerror("Extensa Qwen", f"{notice}\n\nLog: {root / 'extensa-desktop' / 'launch.log'}", parent=window)
            elif notice is None:
                window.withdraw()
            else:
                status.set(notice)
        window.after(100, update)
    window.protocol("WM_DELETE_WINDOW", window.iconify)
    threading.Thread(target=work, daemon=False).start()
    window.after(50, update)
    window.mainloop()
    if failure is not None:
        if sys.stderr:
            print(failure, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if "--smoke" not in sys.argv and os.environ.get("EXTENSA_DESKTOP_SMOKE") != "1":
            ctypes.windll.user32.MessageBoxW(None, str(error), "Extensa Qwen", 0x10)
        elif sys.stderr:
            print(error, file=sys.stderr)
        raise SystemExit(1)
