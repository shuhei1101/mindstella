"""応答の状態（選択待ち・待ち行列の入力で始まった応答）と、画面のセッションの情報の結合テストの補助。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from json_values import as_dict

from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    DialogView,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .response_helpers import replace_json, response_file

if TYPE_CHECKING:
    from pathlib import Path

    from session_fixtures import SessionWorld
    from workspace_fixtures import McpServer

# 応答の状態を見回る間隔と、テストが指定する秒数
ACTIVITY_INTERVAL_ENV = "MINDSTELLA_ACTIVITY_WATCH_INTERVAL"
ACTIVITY_INTERVAL_SEC = 1.0

# 見回りが 2 回以上実行されるまで待つ秒数
TWO_ROUNDS_SEC = ACTIVITY_INTERVAL_SEC * 2 + 0.5

# 動いていないセッションの見回りと、入力の応答の始まりを待つ上限が、テストの間に働かないようにする秒数
INPUT_WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"
START_TIMEOUT_ENV = "MINDSTELLA_RESPONSE_START_TIMEOUT"
LONG_SEC = "600"

# 入力欄と同じ枠線と、管理画面の枠線
BORDER = "─" * 80
PANEL_BORDER = "▔" * 80


def screen_view(*rows: str) -> PaneView:
    """入力欄の代わりに rows を描く画面を作る。"""
    return PaneView(dialogs=(DialogView(rows=rows, closes=False),))


# 質問の選択（1 問・複数）と、計画の承認の画面（2.1.358 の表示）
QUESTION_VIEW = screen_view(
    "会話の表示",
    "",
    BORDER,
    "  Ask · 好きな色",
    "  好きな色はどれですか？",
    "  ❯ 1. 赤",
    "    2. 青",
    "  ↑/↓ to navigate · enter to select · esc to cancel",
)
QUESTIONS_VIEW = screen_view(
    "会話の表示",
    BORDER,
    "  Ask  好きな色   好きな果物   Submit",
    "  ❯ 1. [ ] りんご",
    "  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel",
)
PLAN_VIEW = screen_view(
    PANEL_BORDER,
    "   Ready to code?",
    "   Would you like to proceed?",
    "   ❯ 1. Yes, and use auto mode",
    "   ctrl+g to edit in VS Code · esc to cancel",
)

# 応答中の表示と、空の入力欄
WORKING_VIEW = PaneView(working=True)
IDLE_VIEW = PaneView(responding=False)


@dataclass(frozen=True, kw_only=True)
class ActivityPane:
    """画面を決められる偽の Claude Code で動く、MindStella のセッション。"""

    world: SessionWorld
    claude: PaneClaude

    @property
    def workspace_id(self) -> str:
        """ワークスペースの ID。"""
        return self.claude.workspace_id

    @property
    def session_file(self) -> Path:
        """session.json のファイル。"""
        return self.world.session_file(self.workspace_id)

    def session(self) -> dict[str, object]:
        """session.json を読み込む。"""
        return as_dict(self.world.read_session(self.workspace_id))

    def update_session(self, **values: object) -> None:
        """session.json の値を書き換える。"""
        replace_json(self.session_file, {**self.session(), **values})

    def write_response(self, record: dict[str, object]) -> None:
        """応答の記録を、このセッションの記録として置き換える。"""
        replace_json(response_file(self.session_file), {**record, "session": self.claude.session_id})

    def info(self) -> dict[str, object]:
        """画面の MindStella のセッションの状態を取得する。"""
        status, body = self.world.api("GET", f"/w/{self.workspace_id}/api/session")
        assert status == 200, body
        return body


def start_activity_server(world: SessionWorld, **env: str) -> McpServer:
    """画面を決められる偽の Claude Code を使用し、応答の状態を短い間隔で見回る常駐サーバーを起動する。"""
    install_screen_claude(world, FIRST_ANSWER_VIEW)
    return world.start(
        {
            "CLAUDE_CONFIG_DIR": str(world.root / "account"),
            ACTIVITY_INTERVAL_ENV: str(ACTIVITY_INTERVAL_SEC),
            INPUT_WATCH_INTERVAL_ENV: LONG_SEC,
            START_TIMEOUT_ENV: LONG_SEC,
            **env,
        }
    )


def start_activity_pane(world: SessionWorld, name: str = "家計簿", view: PaneView = IDLE_VIEW) -> ActivityPane:
    """起動の最初の入力に応答し終えたセッションを起動し、view の画面を出す。"""
    return ActivityPane(world=world, claude=start_answering_claude(world, name, view))


def assistant_row(tokens: int, *, model: str = "claude-opus-5-6", text: str = "応答の本文", **changes: object) -> dict[str, object]:
    """使用中のトークン数の合計が tokens になる、応答の行を作る。"""
    usage = {
        "input_tokens": tokens - 30,
        "cache_creation_input_tokens": 10,
        "cache_read_input_tokens": 20,
        "output_tokens": 777,
    }
    message: dict[str, object] = {"role": "assistant", "model": model, "usage": usage, "content": [{"type": "text", "text": text}]}
    return {"type": "assistant", "effort": "high", "message": message, **changes}
