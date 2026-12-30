"""止まる側の Claude Code を、専用の tmux のサーバーで起動・操作・画面の取得をする。"""
from __future__ import annotations
import os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "plugins/mindstella/skills/mindmap/scripts"))
import claude_input, claude_screen  # noqa: E402

BASE = Path.home() / ".local/share/mindstella-poc"
SOCK = str(BASE / "tmux.sock")
KEEP = ("HOME", "PATH", "USER", "LANG", "SHELL", "LOGNAME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
ENV = {k: os.environ[k] for k in KEEP if k in os.environ} | {"TERM": "xterm-256color"}


def tmux(*args: str, check: bool = True) -> str:
    done = subprocess.run(["tmux", "-S", SOCK, *args], env=ENV, capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout


def start(name: str, folder: Path, size: str = "187x46", model: str = "sonnet", extra: tuple[str, ...] = ()) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    w, h = size.split("x")
    tmux("new-session", "-d", "-s", name, "-x", w, "-y", h, "-c", str(folder),
         "claude-balancer", "exec", "--client", "mindstella", "--", "claude", "--model", model, *extra)
    tmux("set-option", "-t", name, "remain-on-exit", "on")


def screen(name: str):
    return claude_input.read_screen(SOCK, f"{name}:0.0", deadline=time.monotonic() + 10)


def say(name: str, text: str) -> None:
    tmux("send-keys", "-t", f"{name}:0.0", "-l", text)
    time.sleep(1)
    tmux("send-keys", "-t", f"{name}:0.0", "Enter")


def wait(name: str, cond, timeout: float) -> object:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = screen(name)
        if not isinstance(s, str) and cond(s):
            return s
        time.sleep(1)
    return None


def show(s) -> str:
    return s if isinstance(s, str) else f"[cursor_visible={s.cursor_visible} input_box={claude_screen.input_box(s)}]\n" + "\n".join(s.rows).rstrip()
