"""Claude Code の画面を描く偽の Claude Code と、その画面を決めて受けた入力を参照する操作（MCP の再接続・コメントの入力・見回りの結合テストの補助）。

偽の Claude Code は、画面の指定のファイルが書き換わるたびに描き直し、受けた貼り付け・Enter・Esc・文字を記録する。
`-p` で起動された場合は、画面を描かずに救助エージェントとして動く（指定は `permission_dialog_helpers.py` の `JudgeMock`）。
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, cast

from session_fixtures import HOOK_SCRIPT, SYSTEM_PATH, SessionWorld, wait_until

# ペインへ入力される Claude Code のコマンド
RECONNECT_COMMAND = "/mcp reconnect all"

# 偽の Claude Code が起動の最初の入力に応答する秒数
FIRST_ANSWER_SEC = 0.1

# 入力を確定したときの偽の Claude Code の動き。
# queue は待ち行列に入れ、respond は会話の記録に書き込んで応答の始まりと終わりのフックを叩き、
# record は会話の記録に書き込むだけでフックを叩かず、swallow は何もしない
type Answer = Literal["queue", "respond", "record", "swallow"]

# 再接続できた結果の行
RECONNECTED_LINE = "Reconnected 1 of 1 MCP server"

# 偽の Claude Code（端末を 1 文字ずつ読み込む状態にし、画面の指定のファイルのとおりに描く）
SCREEN_CLAUDE = """#!{python}
import json, os, re, select, subprocess, sys, time, tty

record = {record!r}
hook = {hook!r}
pid = os.getpid()

if "-p" in sys.argv:
    # 救助エージェント: 受けた材料を記録し、決めた結果を返却する
    entry = {{"pid": pid, "at": time.monotonic(), "args": sys.argv[1:], "request": sys.stdin.read()}}
    with open(os.path.join(record, "judge-plan.json"), encoding="utf-8") as stream:
        plan = json.load(stream)
    with open(os.path.join(record, "judges.jsonl"), "a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\\n")
    while plan["held"] and not os.path.exists(os.path.join(record, "judge-release")):
        time.sleep(0.05)
    print(plan["stdout"], flush=True)
    sys.exit(plan["exit_code"])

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
    # 時刻は、端末の時計の巻き戻りの影響を受けない時計で記録する
    with open(base + ".events", "a") as stream:
        stream.write(json.dumps([kind, text, time.monotonic()]) + "\\n")


def send(event, **extra):
    body = {{"session_id": "c-%d" % pid}}
    body.update(extra)
    completed = subprocess.run([sys.executable, hook, event], input=json.dumps(body), text=True, capture_output=True, check=False)
    return completed


def stop():
    # 待っている作業の無い応答の終わり。終了を止められたら、続きの応答を終える
    waiting = {{"background_tasks": [], "session_crons": []}}
    first = send("stop", stop_hook_active=False, **waiting)
    if not first.stdout.strip():
        return first.stderr
    return first.stderr + send("stop", stop_hook_active=True, **waiting).stderr


def append(row):
    with open(transcript, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\\n")


def command_output(text):
    content = "<local-command-stdout>" + text + "</local-command-stdout>"
    append({{"type": "user", "cwd": os.getcwd(), "message": {{"role": "user", "content": content}}}})


def dialog_records(dialog, key):
    # 確認画面の呼び出しの行（rows）か、結果の行（results）を会話の記録に書き込む
    for call in dialog["calls"]:
        path = os.path.join(transcript[:-len(".jsonl")], call["file"]) if call["file"] else transcript
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as stream:
            for row in call[key]:
                stream.write(json.dumps(row, ensure_ascii=False) + "\\n")


def open_dialog(screen):
    if screen["dialogs"]:
        dialog_records(screen["dialogs"][0], "rows")


def close_dialog(screen):
    dialog_records(screen["dialogs"][0], "results")
    screen["dialogs"] = screen["dialogs"][1:]
    open_dialog(screen)


def draw(screen):
    width = os.get_terminal_size(0).columns
    rows = ["会話の表示", *screen["history"]]
    # 応答中の表示
    if screen["working"] or stop_due is not None:
        rows += ["✻ Mustering… (5s)", ""]
    cursor = None
    if screen["dialogs"]:
        rows = list(screen["dialogs"][0]["rows"])
    elif screen["panel_depth"]:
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
    global stop_due, answers
    text = screen["pasted"] or screen["typed"]
    screen["typed"] = screen["pasted"] = ""
    note("enter", text)
    if text == "/exit":
        send("session-end", reason="prompt_input_exit")
        sys.exit(0)
    if text == {command!r}:
        return None if screen["result"] is None else time.monotonic() + screen["result_delay"]
    if screen["answer"] == "queue":
        # 応答の途中の入力は、待ち行列に入る
        append({{"type": "queue-operation", "operation": "enqueue"}})
    elif screen["answer"] != "swallow":
        answers += 1
        prompt_id = "p-%d" % answers
        append({{"type": "user", "cwd": os.getcwd(), "promptId": prompt_id, "message": {{"role": "user", "content": text}}}})
        if screen["answer"] == "respond":
            time.sleep(screen["answer_delay"])
            send("prompt-submit", prompt_id=prompt_id, prompt=text)
            note("start")
            stop_due = time.monotonic() + screen["answer_sec"]
    return None


def insert(screen, text):
    # 複数行の貼り付けは、改行の数だけを出す表示に省略する
    lines = text.count("\\n")
    if lines:
        screen["pasted"] = screen["typed"] + text
        screen["typed"] += "[Pasted text #1 +%d lines]" % lines
    else:
        screen["typed"] += text
        if screen["pasted"]:
            screen["pasted"] += text


def take(buffer, waited):
    # 先頭の入力 1 つを (種類, 文字列, 残り) で返却する。続きを待つ場合は None
    if buffer.startswith(PASTE_START):
        end = buffer.find(PASTE_END)
        if end < 0:
            return None
        return "paste", buffer[len(PASTE_START):end].decode("utf-8").replace("\\r", "\\n"), buffer[end + len(PASTE_END):]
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
send("session-start", source="startup")
write(base + ".transcript", transcript)
screen, version, width, buffer, due = {view!r}, 0, 0, b"", None
# 応答を終える時刻（応答していなければ None）と、応答した回数
stop_due, answers = None, 0
while True:
    # 画面の指定が書き換わった: 指定のとおりに置き換える
    if os.path.exists(base + ".json"):
        with open(base + ".json", encoding="utf-8") as stream:
            wanted = json.load(stream)
        if wanted["version"] != version:
            screen, version, width = wanted["screen"], wanted["version"], 0
            open_dialog(screen)
    # テストがフックを依頼した: このプロセスから叩き、標準エラーを返却する
    if os.path.exists(base + ".hook"):
        with open(base + ".hook", encoding="utf-8") as stream:
            wanted = json.load(stream)
        os.remove(base + ".hook")
        if wanted["event"] == "stop" and not wanted["extra"]:
            errors = stop()
        else:
            errors = send(wanted["event"], **wanted["extra"]).stderr
        write(base + ".hooked", json.dumps(errors))
    # 結果を出す時刻になった: 応答の途中は通知に、途中でなければ会話の記録に出す
    if due is not None and time.monotonic() >= due:
        due, width = None, 0
        if screen["responding"]:
            screen["notice"] = screen["result"]
        else:
            command_output(screen["result"])
    # 応答を終える時刻になった
    if stop_due is not None and time.monotonic() >= stop_due:
        stop_due, width = None, 0
        stop()
        note("stop")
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
        accepts = not screen["panel_depth"] and not screen["selection"] and not screen["dialogs"]
        if kind == "return" and accepts:
            due = confirm(screen)
        else:
            note("enter" if kind == "return" else kind, text)
            if kind == "key" and text == "1" and screen["dialogs"] and screen["dialogs"][0]["closes"]:
                close_dialog(screen)
            elif kind == "escape" and screen["panel_depth"]:
                screen["panel_depth"] -= 1
            elif kind in ("paste", "key") and accepts:
                insert(screen, text)
"""


@dataclass(frozen=True, kw_only=True)
class DialogCall:
    """確認画面が回答を待つ、ツールの呼び出し 1 件の会話の記録。"""

    # 画面を描く前に書き込む行と、画面が閉じるときに書き込む結果の行
    rows: tuple[dict[str, object], ...]
    results: tuple[dict[str, object], ...]
    # 書き込む記録（空ならメインの会話、`subagents/` の下ならサブエージェント）
    file: str = ""


@dataclass(frozen=True, kw_only=True)
class DialogView:
    """偽の Claude Code が入力欄の代わりに描く、選択を求める画面 1 つ。"""

    rows: tuple[str, ...]
    calls: tuple[DialogCall, ...] = ()
    # キー `1` を受けたら閉じるか
    closes: bool = True


@dataclass(frozen=True, kw_only=True)
class PaneView:
    """偽の Claude Code が描く画面と、入力を確定したときの動き。"""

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
    # 順に出す確認画面（先頭を描き、閉じたら次を描く。無くなれば入力欄に戻る）
    dialogs: tuple[DialogView, ...] = ()
    # 入力欄の上の、会話の本文の行
    history: tuple[str, ...] = ()
    # 応答中の表示を出すか
    working: bool = False
    # typed が省略された貼り付けの表示の場合の、元の文字列
    pasted: str = ""
    # `/mcp reconnect all` のほかの入力を確定したときの動きと、respond が応答する秒数
    answer: Answer = "queue"
    answer_sec: float = 0.2
    # respond が、入力を確定してから応答を始める（UserPromptSubmit を叩く）までの秒数
    answer_delay: float = 0.0


# 起動の最初の入力に、すぐ応答し終える画面
FIRST_ANSWER_VIEW = PaneView(answer="respond", answer_sec=FIRST_ANSWER_SEC)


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
        return [(kind, text) for kind, text, _at in self._events() if kind not in ("start", "stop")]

    def entered(self) -> list[tuple[str, float]]:
        """確定した入力の文字列と、確定した時刻（巻き戻らない時計の秒）を、受けた順に返却する。"""
        return [(text, at) for kind, text, at in self._events() if kind == "enter"]

    def wait_response(self) -> None:
        """確定した入力の応答の始まりを、常駐サーバーが記録し終えるまで待つ。"""
        wait_until(lambda: any(kind == "start" for kind, _text, _at in self._events()))

    def stopped(self) -> list[float]:
        """応答を終えた時刻（巻き戻らない時計の秒）を、終えた順に返却する。"""
        return [at for kind, _text, at in self._events() if kind == "stop"]

    def send_hook(self, event: str, **extra: object) -> None:
        """偽の Claude Code から、MindStella のセッションのフックを叩く（戻った時点で、常駐サーバーが記録し終えている）。

        `stop` の extra を省くと、待っている作業の無い応答の終わりにし、終了を止められたら続きの応答も終える。
        テストのプロセスから叩くと、テストを実行した Claude Code の PID を送信し、子の Claude と判定されることがある。
        """
        request, result = self._path("hook"), self._path("hooked")
        result.unlink(missing_ok=True)
        waiting = request.with_suffix(".hook-writing")
        waiting.write_text(json.dumps({"event": event, "extra": extra}), encoding="utf-8")
        os.replace(waiting, request)
        wait_until(result.exists)
        # 送信できない場合も終了コードは 0 のため、標準エラーで確認する
        assert json.loads(result.read_text(encoding="utf-8")) == ""

    def append_transcript(self, row: dict[str, object]) -> None:
        """会話の記録に 1 行を追記する。"""
        with self.transcript().open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    def in_mode(self) -> bool:
        """ペインが tmux のコピーモードなどのモードの途中かを返却する。"""
        shown = self.world.tmux("display-message", "-p", "-t", f"={self.workspace_id}:", "#{pane_in_mode}")
        return shown.stdout.strip() == "1"

    def text(self) -> str:
        """ペインの表示を返却する。"""
        return self.world.tmux("capture-pane", "-p", "-t", f"={self.workspace_id}:").stdout

    def transcript(self) -> Path:
        """偽の Claude Code が追記する会話の記録を返却する。"""
        return Path(self._path("transcript").read_text(encoding="utf-8"))

    def wait_first_input(self) -> None:
        """常駐サーバーが起動の後に貼る最初の入力を受けるまで待ち、受けた入力の記録を空にする。"""
        wait_until(lambda: self.entered())
        self._path("events").unlink()

    def wait_first_answer(self) -> None:
        """起動の後に貼る最初の入力に応答し終えるまで待ち、受けた入力の記録を空にする。"""
        wait_until(lambda: any(kind == "stop" for kind, _text, _at in self._events()))
        self._path("events").unlink()

    def _events(self) -> list[tuple[str, str, float]]:
        """受けた入力と、応答を始めた時点・終えた時点の記録を返却する。"""
        path = self._path("events")
        if not path.exists():
            return []
        # 書き込みかけの最後の行は参照しない
        lines = path.read_text(encoding="utf-8").split("\n")[:-1]
        return [cast("tuple[str, str, float]", tuple(cast("list[object]", json.loads(line)))) for line in lines]

    def _path(self, suffix: str) -> Path:
        """偽の Claude Code と受け渡すファイルを返却する。"""
        return self.world.record_dir / f"pane-{self.workspace_id}.{suffix}"

    def _drawn(self) -> list[str]:
        """最後に描いた画面の指定の番号と、描いた幅を返却する（まだ描いていなければ空）。"""
        path = self._path("drawn")
        return path.read_text(encoding="utf-8").split() if path.exists() else []


def install_screen_claude(world: SessionWorld, view: PaneView | None = None) -> None:
    """`PATH` の先頭の claude を、画面を描く偽の Claude Code に置き換える。view は、起動した時点の画面と動き。"""
    world.waits_first_answer = False
    python = shutil.which("python3", path=SYSTEM_PATH)
    assert python is not None
    path = world.tools_dir / "claude"
    path.write_text(
        SCREEN_CLAUDE.format(
            python=python, record=str(world.record_dir), hook=str(HOOK_SCRIPT), command=RECONNECT_COMMAND, view=asdict(view or PaneView())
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


def start_answering_claude(world: SessionWorld, name: str, view: PaneView) -> PaneClaude:
    """起動の最初の入力に応答し終えた MindStella のセッションを起動し、view の画面を出して返却する。

    `install_screen_claude` に `FIRST_ANSWER_VIEW` を指定しておく。
    """
    workspace_id = str(world.create_workspace(name)["id"])
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    claude = PaneClaude(world=world, workspace_id=workspace_id, session_id=str(body["session"]))
    claude.wait_first_answer()
    claude.show(view)
    return claude
