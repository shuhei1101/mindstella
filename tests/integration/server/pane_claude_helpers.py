"""Claude Code の画面を描く偽の Claude Code と、その画面を決めて受けた入力を参照する操作（MCP の再接続の結合テストの補助）。

偽の Claude Code は、画面の指定のファイルが書き換わるたびに描き直し、受けた貼り付け・Enter・Esc・文字を記録する。
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import cast

from session_fixtures import HOOK_SCRIPT, SYSTEM_PATH, SessionWorld, wait_until

# ペインへ入力される Claude Code のコマンド
RECONNECT_COMMAND = "/mcp reconnect all"

# 再接続できた結果の行
RECONNECTED_LINE = "Reconnected 1 of 1 MCP server"

# 偽の Claude Code（端末を 1 文字ずつ読み込む状態にし、画面の指定のファイルのとおりに描く）
SCREEN_CLAUDE = """#!{python}
import json, os, re, select, subprocess, sys, time, tty

record = {record!r}
hook = {hook!r}
pid = os.getpid()
base = os.path.join(record, "pane-" + os.environ["MINDSTELLA_WORKSPACE"])
folder = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(os.getcwd()))
transcript = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects", folder, "c-%d.jsonl" % pid)
os.makedirs(os.path.dirname(transcript), exist_ok=True)
PASTE_START, PASTE_END = b"\\x1b[200~", b"\\x1b[201~"


def write(path, text):
    # 読み込む側が書き込みかけの中身を参照しないよう、一時ファイルから置き換える
    with open(path + ".tmp", "w") as stream:
        stream.write(text)
    os.replace(path + ".tmp", path)


def note(kind, text=""):
    with open(base + ".events", "a") as stream:
        stream.write(json.dumps([kind, text]) + "\\n")


def append(row):
    with open(transcript, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\\n")


def command_output(text):
    content = "<local-command-stdout>" + text + "</local-command-stdout>"
    append({{"type": "user", "cwd": os.getcwd(), "message": {{"role": "user", "content": content}}}})


def draw(screen):
    width = os.get_terminal_size(0).columns
    rows = ["会話の表示"]
    cursor = None
    if screen["panel_depth"]:
        # 管理画面: 1 はサーバーの一覧、2 はサーバーの詳細
        detail = screen["panel_depth"] > 1
        rows += ["▔" * width, "  MCP server" if detail else "  MCP servers", "  ❯ Reconnect" if detail else "  ❯ pa"]
    elif screen["selection"]:
        rows += ["─" * width, " Do you want to proceed?", " ❯ 1. Yes"]
    else:
        rows += [screen["notice"].rjust(width - 1), "─" * width]
        cursor = len(rows) + 1
        rows += ["❯\\xa0" + screen["typed"] + "\\x1b[2m" + screen["suggestion"] + "\\x1b[0m", "─" * width, "  状態の行"]
    drawn = "\\x1b[2J\\x1b[H" + "\\r\\n".join(rows)
    # 入力欄の無い画面では、カーソルを隠す
    drawn += "\\x1b[?25l" if cursor is None else "\\x1b[?25h\\x1b[%d;3H" % cursor
    os.write(1, drawn.encode("utf-8"))
    return width


def confirm(screen):
    text, screen["typed"] = screen["typed"], ""
    note("enter", text)
    if text == {command!r}:
        return None if screen["result"] is None else time.monotonic() + screen["result_delay"]
    # 応答の途中の入力は、待ち行列に入る
    append({{"type": "queue-operation", "operation": "enqueue"}})
    return None


def take(buffer, waited):
    # 先頭の入力 1 つを (種類, 文字列, 残り) で返却する。続きを待つ場合は None
    if buffer.startswith(PASTE_START):
        end = buffer.find(PASTE_END)
        if end < 0:
            return None
        return "paste", buffer[len(PASTE_START):end].decode("utf-8"), buffer[end + len(PASTE_END):]
    if PASTE_START.startswith(buffer) and not waited:
        return None
    if buffer[:1] == b"\\x1b":
        return "escape", "", buffer[1:]
    if buffer[:1] == b"\\r":
        return "return", "", buffer[1:]
    end = min(at for at in (buffer.find(b"\\r"), buffer.find(b"\\x1b"), len(buffer)) if at >= 0)
    return "key", buffer[:end].decode("utf-8", errors="replace"), buffer[end:]


tty.setraw(0)
os.write(1, b"\\x1b[?2004h")
subprocess.run([sys.executable, hook, "session-start"], input=json.dumps({{"session_id": "c-%d" % pid, "source": "startup"}}), text=True, check=False)
write(base + ".transcript", transcript)
screen, version, width, buffer, due = {view!r}, 0, 0, b"", None
while True:
    # 画面の指定が書き換わった: 指定のとおりに置き換える
    if os.path.exists(base + ".json"):
        with open(base + ".json", encoding="utf-8") as stream:
            wanted = json.load(stream)
        if wanted["version"] != version:
            screen, version, width = wanted["screen"], wanted["version"], 0
    # 結果を出す時刻になった: 応答の途中は通知に、途中でなければ会話の記録に出す
    if due is not None and time.monotonic() >= due:
        due, width = None, 0
        if screen["responding"]:
            screen["notice"] = screen["result"]
        else:
            command_output(screen["result"])
    if width != os.get_terminal_size(0).columns:
        width = draw(screen)
        write(base + ".drawn", "%d %d" % (version, width))
    ready = bool(select.select([0], [], [], 0.02)[0])
    if ready:
        chunk = os.read(0, 4096)
        if not chunk:
            sys.exit(0)
        buffer += chunk
    while buffer:
        taken = take(buffer, not ready)
        if taken is None:
            break
        kind, text, buffer = taken
        width = 0
        accepts = not screen["panel_depth"] and not screen["selection"]
        if kind == "return" and accepts:
            due = confirm(screen)
        else:
            note("enter" if kind == "return" else kind, text)
            if kind == "escape" and screen["panel_depth"]:
                screen["panel_depth"] -= 1
            elif kind in ("paste", "key") and accepts:
                screen["typed"] += text
"""


@dataclass(frozen=True, kw_only=True)
class PaneView:
    """偽の Claude Code が描く画面と、`/mcp reconnect all` を受けたときの動き。"""

    # 応答の途中か（途中なら結果を入力欄の上の通知に、途中でなければ会話の記録に出す）
    responding: bool = True
    # 出す結果の行。None なら結果を出さない
    result: str | None = RECONNECTED_LINE
    # Enter を受けてから結果を出すまでの秒数
    result_delay: float = 0.0
    # 前から出ている通知
    notice: str = ""
    # 入力欄にある書きかけの文字と、薄い文字の候補
    typed: str = ""
    suggestion: str = ""
    # 開いている `/mcp` の管理画面の階層（0 は開いていない・1 は一覧・2 は詳細）
    panel_depth: int = 0
    # 選択を求める画面を出しているか
    selection: bool = False


@dataclass
class PaneClaude:
    """MindStella のセッションのペインで動く、偽の Claude Code。"""

    world: SessionWorld
    workspace_id: str
    session_id: str
    _version: int = field(default=0, init=False)

    def show(self, view: PaneView) -> None:
        """画面を view に置き換え、描き終わるまで待つ。"""
        self._version += 1
        path = self._path("json")
        waiting = path.with_suffix(".writing")
        waiting.write_text(
            json.dumps({"version": self._version, "screen": asdict(view)}, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(waiting, path)
        wait_until(lambda: self._drawn()[:1] == [str(self._version)])

    def resize(self, columns: int) -> None:
        """ペインの幅を変え、その幅で描き終わるまで待つ。"""
        resized = self.world.tmux("resize-window", "-t", f"={self.workspace_id}:", "-x", str(columns), "-y", "24")
        assert resized.returncode == 0, resized.stderr
        wait_until(lambda: self._drawn()[1:] == [str(columns)])

    def events(self) -> list[tuple[str, str]]:
        """受けた入力（paste・enter・escape・key）と文字列を、受けた順に返却する。"""
        path = self._path("events")
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        rows = [cast("list[str]", json.loads(line)) for line in lines]
        return [(kind, text) for kind, text in rows]

    def text(self) -> str:
        """ペインの表示を返却する。"""
        return self.world.tmux("capture-pane", "-p", "-t", f"={self.workspace_id}:").stdout

    def transcript(self) -> Path:
        """偽の Claude Code が追記する会話の記録を返却する。"""
        return Path(self._path("transcript").read_text(encoding="utf-8"))

    def wait_first_input(self) -> None:
        """常駐サーバーが起動の後に貼る最初の入力を受けるまで待ち、受けた入力の記録を空にする。"""
        wait_until(lambda: any(kind == "enter" for kind, _ in self.events()))
        self._path("events").unlink()

    def _path(self, suffix: str) -> Path:
        """偽の Claude Code と受け渡すファイルを返却する。"""
        return self.world.record_dir / f"pane-{self.workspace_id}.{suffix}"

    def _drawn(self) -> list[str]:
        """最後に描いた画面の指定の番号と、描いた幅を返却する（まだ描いていなければ空）。"""
        path = self._path("drawn")
        return path.read_text(encoding="utf-8").split() if path.exists() else []


def install_screen_claude(world: SessionWorld) -> None:
    """`PATH` の先頭の claude を、画面を描く偽の Claude Code に置き換える。"""
    python = shutil.which("python3", path=SYSTEM_PATH)
    assert python is not None
    path = world.tools_dir / "claude"
    path.write_text(
        SCREEN_CLAUDE.format(
            python=python, record=str(world.record_dir), hook=str(HOOK_SCRIPT), command=RECONNECT_COMMAND, view=asdict(PaneView())
        ),
        encoding="utf-8",
    )
    path.chmod(0o755)


def start_pane_claude(world: SessionWorld, name: str, view: PaneView | None = None) -> PaneClaude:
    """フォルダ name のワークスペースに MindStella のセッションを起動し、view の画面を出して返却する。"""
    workspace_id = str(world.create_workspace(name)["id"])
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    claude = PaneClaude(world=world, workspace_id=workspace_id, session_id=str(body["session"]))
    claude.wait_first_input()
    claude.show(view or PaneView())
    return claude
