"""API の接続の切断の後に、StopFailure の検知と文の入力で応答を再開できるかを、実際の Claude Code で確認する。

認証情報は使用しない。一時の HOME と偽の認証の値で起動し、要求は全てローカルの偽の API に送信する。
使用方法: python3 verify.py {結果の JSON} [ケースの番号...]
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins/mindstella/src"))
from mindstella.features.claude_input import claude_screen  # noqa: E402

FIRST = "POC-FIRST: 2 つの作業を順に進めてください"
RESUME = (
    "POC-RESUME: 前の応答が API のエラーで途切れました。\n"
    "実行済みの作業を確認してから、途切れた作業を続けてください。"
)
CUT_TEXT = "偽の応答（cut）。"
CUT_ERROR = "API Error: Connection lost mid-response."
TOOL_ID = "toolu_poc_0001"
TOOL_OUTPUT = "poc-tool-result"
MODEL = "claude-opus-5-6"
RUNS = int(os.environ.get("POC_RUNS", "3"))
# 529 のみのケース（再開の入力をしない）
OVERLOADED_CASE = 3
# ケース → 会話の要求に順に返却する動作（最後の動作は繰り返す）
CASES = {1: ["cut", "ok"], 2: ["tool", "cut", "ok"], OVERLOADED_CASE: ["529"], 4: ["cut", "cut", "ok"]}
# 529 の再試行（最大 10 回、間隔は最大 32 秒）が終わるまでの上限（秒）
FAILURE_TIMEOUT = 420
COMMAND_TIMEOUT = 20
HOOK = """import json, sys, time
row = {"at": time.time(), "input": json.load(sys.stdin)}
with open(sys.argv[1], "a") as file:
    file.write(json.dumps(row, ensure_ascii=False) + "\\n")
"""


def wait_for(check, timeout, label):
    """条件が成立するまで待つ。時間内に成立しなければ TimeoutError にする。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.2)
    raise TimeoutError(f"{label}: {timeout} 秒で確認できない")


class FakeApi(ThreadingHTTPServer):
    """ケースの動作を順に返却し、受信した会話の要求を記録する偽の API。"""

    daemon_threads = True

    def __init__(self, actions):
        """空いているポートで待ち受ける。"""
        super().__init__(("127.0.0.1", 0), Handler)
        self.actions, self.log, self.lock = list(actions), [], threading.Lock()

    def next_action(self, body):
        """会話の要求に返却する動作を決めて、要求を記録する。"""
        # 題名の生成などの補助の要求（Bash のツールを持たない）: 正常に応答し、数えない
        if not any(tool.get("name") == "Bash" for tool in body.get("tools") or []):
            return "ok"
        with self.lock:
            action = self.actions.pop(0) if len(self.actions) > 1 else self.actions[0]
            self.log.append({"at": time.time(), "action": action, "messages": body["messages"]})
            return action


class Handler(BaseHTTPRequestHandler):
    """Messages API のストリーミングの形式で応答する。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        """標準エラーへ記録しない。"""

    def reply(self, status, data):
        """JSON を 1 件返却する。"""
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def reply_error(self, status, kind):
        """API のエラーの形式で返却する。"""
        self.reply(status, {"type": "error", "error": {"type": kind, "message": "poc"}})

    def do_HEAD(self):
        """接続の確認に応答する。"""
        self.send_response(200)
        self.send_header("content-length", "0")
        self.end_headers()

    def do_GET(self):
        """会話以外の要求は、存在しないものとして扱う。"""
        self.reply_error(404, "not_found_error")

    def do_POST(self):
        """会話の要求に、ケースの動作で応答する。"""
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        path = self.path.split("?")[0]
        if path.endswith("/count_tokens"):
            self.reply(200, {"input_tokens": 10})
            return
        if not path.endswith("/messages"):
            self.reply_error(404, "not_found_error")
            return
        action = self.server.next_action(body)
        if action == "529":
            self.reply_error(529, "overloaded_error")
            return
        self.reply_message(body, action)

    def reply_message(self, body, action):
        """文章かツールの呼び出しを 1 ブロック返却する。cut は、ブロックの完了後に切断する。"""
        if action == "tool":
            tool_input = {"command": f"echo {TOOL_OUTPUT}", "description": "PoC"}
            block = {"type": "tool_use", "id": TOOL_ID, "name": "Bash", "input": tool_input}
            start = {**block, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(tool_input)}
            stop = "tool_use"
        else:
            text = CUT_TEXT if action == "cut" else "偽の応答（ok）。"
            block = {"type": "text", "text": text}
            start = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": text}
            stop = "end_turn"
        message = {
            "id": f"msg_{time.time_ns()}",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 1},
        }
        # ストリーミングでない要求: 1 件の JSON で返却する
        if not body.get("stream"):
            self.reply(200, {**message, "content": [block], "stop_reason": stop})
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        self.event("message_start", message=message)
        self.event("content_block_start", index=0, content_block=start)
        self.event("content_block_delta", index=0, delta=delta)
        self.event("content_block_stop", index=0)
        # 切断: ブロックの完了が届いた後、応答が完了する前に接続を閉じる
        if action == "cut":
            time.sleep(0.5)
            self.close_connection = True
            self.connection.shutdown(2)
            return
        self.event(
            "message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage={"output_tokens": 5}
        )
        self.event("message_stop")
        self.wfile.write(b"0\r\n\r\n")

    def event(self, kind, **data):
        """ストリームの出来事を 1 件送信する。"""
        raw = f"event: {kind}\ndata: {json.dumps({'type': kind, **data}, ensure_ascii=False)}\n\n".encode()
        self.wfile.write(b"%x\r\n%s\r\n" % (len(raw), raw))
        self.wfile.flush()


class Pane:
    """専用のソケットの tmux で動作する Claude Code のペイン。"""

    def __init__(self, folder, name):
        """ソケットとセッションの名前を決める。"""
        self.base, self.name = ["tmux", "-S", str(folder / "tmux.sock")], name

    def run(self, *args, text=None):
        """tmux のコマンドを実行し、標準出力を返却する。"""
        return subprocess.run(
            [*self.base, *args], input=text, capture_output=True, text=True, check=True, timeout=COMMAND_TIMEOUT
        ).stdout

    def start(self, work, command, env):
        """Claude Code をペインで起動する。"""
        size = ["-x", "160", "-y", "50"]
        args = ["-f", "/dev/null", "new-session", "-d", "-s", self.name, *size, "-c", str(work), *command]
        subprocess.run([*self.base, *args], env=env, check=True, timeout=COMMAND_TIMEOUT)

    def close(self):
        """唯一のセッションを終了する。専用のソケットのサーバーも終わる。"""
        subprocess.run(
            [*self.base, "kill-session", "-t", self.name], capture_output=True, timeout=COMMAND_TIMEOUT, check=False
        )

    def is_empty(self):
        """入力欄が前面にあり、文字が無く、応答中の表示も無いかを、常駐サーバーと同じ判定で返却する。"""
        state = self.run("display-message", "-p", "-t", self.name, claude_screen.PANE_STATE_FORMAT)
        screen = claude_screen.parse_screen(state + self.run("capture-pane", "-p", "-e", "-t", self.name))
        box = claude_screen.input_box(screen)
        return (
            box is not None
            and not claude_screen.typed_text(screen, box)
            and not claude_screen.is_responding(screen)
        )

    def enter(self, text):
        """常駐サーバーと同じく、貼り付けてから Enter で確定する。"""
        self.run("load-buffer", "-b", "poc", "-", text=text)
        self.run("paste-buffer", "-p", "-d", "-b", "poc", "-t", self.name)
        time.sleep(0.5)
        self.run("send-keys", "-t", self.name, "Enter")


class Events:
    """記録用のフックが受信した入力。"""

    def __init__(self, path):
        """記録のファイルを決める。"""
        self.path = path

    def of(self, kind):
        """指定した種類のフックの記録を、届いた順に返却する。"""
        if not self.path.exists():
            return []
        rows = [json.loads(line) for line in self.path.read_text().splitlines()]
        return [row for row in rows if row["input"]["hook_event_name"] == kind]


def prepare(folder, api):
    """一時の設定・フック・作業フォルダを作成し、起動のコマンドと環境変数を返却する。"""
    home, work = folder / "home", folder / "work"
    config = home / ".claude"
    config.mkdir(parents=True)
    work.mkdir()
    (folder / "hook.py").write_text(HOOK)
    command = f"{sys.executable} {folder / 'hook.py'} {folder / 'events.jsonl'}"
    entry = [{"hooks": [{"type": "command", "command": command}]}]
    settings = {
        "hooks": {kind: entry for kind in ("UserPromptSubmit", "Stop", "StopFailure")},
        "permissions": {"allow": [f"Bash(echo {TOOL_OUTPUT})"]},
    }
    (folder / "settings.json").write_text(json.dumps(settings))
    # 初回の案内と、フォルダの信頼の確認を省略する
    project = {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
    state = {"hasCompletedOnboarding": True, "theme": "dark", "projects": {str(work): project}}
    (config / ".claude.json").write_text(json.dumps(state))
    # 呼び出し元の Claude Code の環境変数と認証を引き継がない
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "TERM": "xterm-256color",
        "CLAUDE_CONFIG_DIR": str(config),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{api.server_port}",
        "ANTHROPIC_AUTH_TOKEN": "poc-dummy-token",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        # 本番のセッションと同じく、端末のカーソルを入力欄に表示する
        "CLAUDE_CODE_NATIVE_CURSOR": "1",
    }
    return [shutil.which("claude"), "--model", MODEL, "--settings", str(folder / "settings.json")], env


def run_case(case, number):
    """1 つのケースを 1 回実行し、成功条件との突き合わせを返却する。"""
    name = f"poc1159-{case}-{number}"
    folder = Path(tempfile.mkdtemp(prefix=f"{name}-"))
    api = FakeApi(CASES[case])
    threading.Thread(target=api.serve_forever, daemon=True).start()
    command, env = prepare(folder, api)
    pane, events = Pane(folder, name), Events(folder / "events.jsonl")
    result = {"case": case, "run": number, "folder": str(folder), "empty_boxes": 0, "error": None}
    try:
        pane.start(folder / "work", command, env)
        wait_for(pane.is_empty, 60, "起動")
        pane.enter(FIRST)
        for count in range(1, failures_of(case) + 1):
            wait_for(lambda c=count: len(events.of("StopFailure")) >= c, FAILURE_TIMEOUT, "StopFailure")
            wait_for(pane.is_empty, COMMAND_TIMEOUT, "失敗の後の入力欄")
            result["empty_boxes"] += 1
            if case != OVERLOADED_CASE:
                pane.enter(RESUME)
        if case != OVERLOADED_CASE:
            wait_for(lambda: events.of("Stop"), 60, "再開後の Stop")
        # フックが重複して届かないことを確認する
        time.sleep(3)
    except TimeoutError as error:
        # 条件を満たさない: 画面を結果に残し、残りのケースを続ける
        result["error"] = str(error)
        result["screen"] = pane.run("capture-pane", "-p", "-t", name)
    finally:
        pane.close()
        api.shutdown()
    return judge(result, api.log, events, folder / "home/.claude/projects")


def failures_of(case):
    """ケースで失敗する応答の数を返却する。"""
    return CASES[case].count("cut") or 1


def judge(result, log, events, transcripts):
    """フック・会話の記録・要求の本文を、成功条件と突き合わせる。"""
    case, expected = result["case"], failures_of(result["case"])
    failed, stops, prompts = events.of("StopFailure"), events.of("Stop"), events.of("UserPromptSubmit")
    rows = [json.loads(line) for path in transcripts.rglob("*.jsonl") for line in path.read_text().splitlines()]
    errors = [row["message"]["content"][0]["text"] for row in rows if row.get("isApiErrorMessage")]
    checks = {
        "detected": [row["input"].get("error") for row in failed] == ["server_error"] * expected,
        "input_box": result["empty_boxes"] == expected,
    }
    if case != OVERLOADED_CASE:
        sessions = {row["input"]["session_id"] for row in [*prompts, *stops, *failed]}
        last = json.dumps(log[-1]["messages"], ensure_ascii=False) if log else ""
        parts = ["POC-FIRST", "POC-RESUME", CUT_TEXT]
        # ツールを実行したケース: 呼び出しと結果も求める
        if case == 2:
            parts += [TOOL_ID, TOOL_OUTPUT, "tool_result"]
        checks["reproduced"] = len(errors) == expected and all(text.startswith(CUT_ERROR) for text in errors)
        checks["resumed"] = len(prompts) == expected + 1 and len(stops) == 1 and len(sessions) == 1
        checks["continued"] = all(part in last for part in parts)
    fields = ("error", "error_details", "last_assistant_message")
    return result | {
        "checks": checks,
        "passed": all(checks.values()) and result["error"] is None,
        "transcript_errors": errors,
        "stop_failures": [{key: row["input"].get(key) for key in fields} for row in failed],
        "hook_counts": {"prompt": len(prompts), "stop": len(stops), "stop_failure": len(failed)},
        "actions": [row["action"] for row in log],
        "seconds_to_failure": round(failed[0]["at"] - log[0]["at"], 1) if failed and log else None,
        "request_gaps": [round(after["at"] - before["at"], 1) for before, after in zip(log, log[1:])],
    }


def main():
    """全てのケースを実行し、結果を JSON と標準出力に残す。"""
    cases = [int(value) for value in sys.argv[2:]] or list(CASES)
    plan = [(case, number) for number in range(1, RUNS + 1) for case in cases]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda item: run_case(*item), plan))
    Path(sys.argv[1]).write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
    for row in results:
        mark = "OK" if row["passed"] else "NG"
        print(row["case"], row["run"], mark, row["checks"], row["actions"], row["seconds_to_failure"], row["error"])
    sys.exit(0 if all(row["passed"] for row in results) else 1)


main()
