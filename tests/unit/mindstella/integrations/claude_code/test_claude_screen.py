"""claude_screen.py（ペインの描画からの Claude Code の画面の判別）の単体テスト。"""

from __future__ import annotations

import pytest

from mindstella.integrations.claude_code import claude_screen
from mindstella.integrations.claude_code.claude_screen import PaneScreen

# 入力欄の枠線と、管理画面の枠線
BORDER = "─" * 40
PANEL_BORDER = "▔" * 40

# 2.1.358 の `/mcp` の管理画面（サーバーの一覧と、サーバーの詳細）の、枠線より下の行
MCP_LIST = ("  MCP servers", "  2 servers", "", "  ❯ ✘ pa", "    ✘ pb", "  ↑/↓ to navigate · enter to view · esc to close")
MCP_DETAIL = ("  pa", "  MCP server", "", "  Status:           ✘ failed", "  ❯ Authenticate", "  ↑/↓ to navigate · enter to select · esc to go back")


def _screen(*rows: str, cursor_row: int = 0, visible: bool = True, typed: tuple[str, ...] | None = None) -> PaneScreen:
    """描画の行とカーソルから画面を作る。typed を省くと、全ての文字が装飾の無い文字になる。"""
    return PaneScreen(
        rows=rows,
        typed_rows=rows if typed is None else typed,
        cursor_visible=visible,
        cursor_row=cursor_row,
        in_mode=False,
    )


def test_parse_screen() -> None:
    """装飾を除き、薄い文字を分ける（正常系）。"""
    # 準備
    output = "1 2 0\n会話\n\x1b[38;5;244m──\n\x1b[39m❯\xa0\x1b[2m候補\x1b[0m"
    # 実行
    screen = claude_screen.parse_screen(output)
    # 検証
    assert screen.rows == ("会話", "──", "❯\xa0候補")
    assert screen.typed_rows[2].strip() == "❯"
    assert screen.cursor_visible is True
    assert screen.cursor_row == 2
    assert screen.in_mode is False


@pytest.mark.parametrize(
    "sequence",
    [
        pytest.param("\x1b[38;5;2m", id="palette_foreground"),
        pytest.param("\x1b[38;2;1;2;3m", id="rgb_foreground"),
        pytest.param("\x1b[48;5;2m", id="palette_background"),
    ],
)
def test_parse_screen_when_color_contains_two(sequence: str) -> None:
    """色の引数の 2 を薄い文字とみなさない（正常系）。"""
    # 実行
    screen = claude_screen.parse_screen(f"1 0 0\n{sequence}文字")
    # 検証
    assert screen.typed_rows == ("文字",)


def test_parse_screen_when_faint_spans_rows() -> None:
    """薄い文字の状態を次の行へ引き継ぐ（正常系）。"""
    # 実行
    screen = claude_screen.parse_screen("0 0 1\n\x1b[2m1 行目\n2 行目\x1b[22m通常")
    # 検証
    assert screen.rows == ("1 行目", "2 行目通常")
    assert screen.typed_rows[1].strip() == "通常"
    assert (screen.cursor_visible, screen.in_mode) == (False, True)


@pytest.mark.parametrize("output", [pytest.param("", id="empty"), pytest.param("1 2\n", id="two_values")])
def test_parse_screen_when_state_invalid(output: str) -> None:
    """状態の行を読み込めない（異常系）。"""
    # 実行・検証
    with pytest.raises(ValueError, match="ペインの状態を読み込めません"):
        claude_screen.parse_screen(output)


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        pytest.param(
            _screen("❯ 過去の入力", "", BORDER, "❯\xa0", BORDER, "  状態", cursor_row=3), (3, 4), id="empty"
        ),
        pytest.param(
            _screen("❯ 過去の入力", BORDER, "❯\xa01 行目", "  2 行目", BORDER, cursor_row=3), (2, 4), id="two_rows"
        ),
        pytest.param(
            _screen("❯ 過去の入力", "─── ↑ 4 more " + BORDER, "  続き", BORDER, cursor_row=2), (2, 3), id="scrolled"
        ),
    ],
)
def test_input_box(screen: PaneScreen, expected: tuple[int, int]) -> None:
    """カーソルのある入力欄を返却する（正常系）。"""
    # 実行
    result = claude_screen.input_box(screen)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    "screen",
    [
        pytest.param(_screen(BORDER, "❯\xa0", BORDER, cursor_row=1, visible=False), id="cursor_hidden"),
        pytest.param(
            _screen(BORDER, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", BORDER, cursor_row=2), id="selection"
        ),
        pytest.param(_screen(BORDER, "❯\xa0", "  状態", cursor_row=1), id="no_bottom_border"),
        pytest.param(_screen(BORDER, "❯\xa0", BORDER, "  状態", cursor_row=3), id="cursor_outside"),
    ],
)
def test_input_box_when_not_front(screen: PaneScreen) -> None:
    """前面が入力欄でない（正常系）。"""
    # 実行
    result = claude_screen.input_box(screen)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        pytest.param((BORDER, "❯\xa0", BORDER), "", id="empty"),
        pytest.param((BORDER, "❯\xa0      ", BORDER), "", id="suggestion"),
        pytest.param((BORDER, "❯\xa0書きかけ", BORDER), "書きかけ", id="typed"),
        pytest.param((BORDER, "❯\xa01 行目", "  2 行目", BORDER), "1 行目\n  2 行目", id="two_rows"),
    ],
)
def test_typed_text(typed: tuple[str, ...], expected: str) -> None:
    """入力の候補を除いて返却する（正常系）。"""
    # 準備
    screen = _screen(*typed, cursor_row=1)
    # 実行
    result = claude_screen.typed_text(screen, (1, len(typed) - 1))
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        pytest.param(
            _screen("✻ Working…", "      Reconnected 1 of 1 MCP server", BORDER, "❯\xa0", BORDER, cursor_row=3),
            "Reconnected 1 of 1 MCP server",
            id="notice",
        ),
        pytest.param(_screen("会話", "", BORDER, "❯\xa0", BORDER, cursor_row=3), "", id="blank"),
        pytest.param(_screen("Reconnected 1 of 1 MCP server", PANEL_BORDER, visible=False), "", id="no_input"),
        pytest.param(_screen(BORDER, "❯\xa0", BORDER, cursor_row=1), "", id="border_first"),
    ],
)
def test_row_above_input(screen: PaneScreen, expected: str) -> None:
    """枠線の直前の行を返却する（正常系）。"""
    # 実行
    result = claude_screen.row_above_input(screen)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("rows", "first"),
    [pytest.param(MCP_LIST, "MCP servers", id="list"), pytest.param(MCP_DETAIL, "pa", id="detail")],
)
def test_mcp_panel(rows: tuple[str, ...], first: str) -> None:
    """一覧と詳細を管理画面とみなす（正常系）。"""
    # 実行
    panel = claude_screen.mcp_panel(_screen("会話", PANEL_BORDER, *rows, visible=False))
    # 検証
    assert panel is not None
    assert panel[0] == first
    assert len(panel) == len(rows)


@pytest.mark.parametrize(
    "screen",
    [
        pytest.param(
            _screen(PANEL_BORDER, "MCP servers", BORDER, "❯\xa0", BORDER, cursor_row=3), id="text_in_conversation"
        ),
        pytest.param(_screen(PANEL_BORDER, "  Settings", "  ❯ Theme", visible=False), id="other_panel"),
        pytest.param(_screen(BORDER, " MCP servers", " ❯ 1. Yes", visible=False), id="selection"),
    ],
)
def test_mcp_panel_when_other_screen(screen: PaneScreen) -> None:
    """ほかの画面は管理画面とみなさない（正常系）。"""
    # 実行
    panel = claude_screen.mcp_panel(screen)
    # 検証
    assert panel is None


@pytest.mark.parametrize(
    ("screen", "expected"),
    [
        pytest.param(
            _screen("本文", "", "✻ Mustering… (5s · ↓ 12 tokens)", "", BORDER, "❯\xa0", BORDER, cursor_row=5),
            True,
            id="with_elapsed",
        ),
        pytest.param(
            _screen("本文", "", "✶ Mustering…", "", BORDER, "❯\xa0", BORDER, cursor_row=5), True, id="without_elapsed"
        ),
        pytest.param(
            _screen(
                "✽ 調査する… (1m 2s)",
                "  ⎿  ◼ 調査する",
                "     ◻ 修正する",
                "",
                BORDER,
                "❯\xa0",
                BORDER,
                cursor_row=5,
            ),
            True,
            id="with_tasks",
        ),
        pytest.param(
            _screen("✻ Mustering… (5s)", "", BORDER, "❯\xa0書きかけ", BORDER, "  状態", cursor_row=3),
            True,
            id="typed",
        ),
        pytest.param(
            _screen("本文", BORDER, "❯\xa0", BORDER, "  esc to interrupt", cursor_row=2), True, id="hint_only"
        ),
        pytest.param(
            _screen("✻ Worked for 5s · done 5:42 PM", "", BORDER, "❯\xa0", BORDER, cursor_row=3),
            False,
            id="finished",
        ),
        pytest.param(
            _screen("● 結果", "  * 確認中…", "", BORDER, "❯\xa0", BORDER, cursor_row=4), False, id="text_in_body"
        ),
        pytest.param(
            _screen("✻ Mustering… (5s)", BORDER, " ❯ 1. Yes", BORDER, cursor_row=2, visible=False),
            None,
            id="selection",
        ),
    ],
)
def test_is_responding(screen: PaneScreen, *, expected: bool | None) -> None:
    """応答中と、終わった後を見分ける（正常系）。"""
    # 実行
    result = claude_screen.is_responding(screen)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("[Pasted text #1 +4 lines]", 4, id="one"),
        pytest.param("[Pasted text #12 +63 lines]", 63, id="two_digits"),
        pytest.param("前の文 [Pasted text #1 +4 lines]", None, id="text_before"),
        pytest.param("[Pasted text #1 +4 lines][Pasted text #2 +5 lines]", None, id="two_displays"),
        pytest.param("", None, id="empty"),
    ],
)
def test_pasted_newlines(text: str, expected: int | None) -> None:
    """表示が 1 つだけの場合に返却する（正常系）。"""
    # 実行
    result = claude_screen.pasted_newlines(text)
    # 検証
    assert result == expected


# 2.1.358 の質問の選択（1 問・複数）と、計画の承認の画面
QUESTION = (
    "❯ 質問して",
    "",
    BORDER,
    "  Ask · 好きな色",
    "  好きな色はどれですか？",
    "  ❯ 1. 赤",
    "  enter to select · esc to cancel",
    "",
)
QUESTIONS = (
    "❯ 質問して",
    BORDER,
    "  Ask  好きな色 ✔   好きな果物   Submit",
    "  ❯ 1. [ ] りんご",
    "  space to toggle · esc to cancel",
)
PLAN = (
    PANEL_BORDER,
    "   Ready to code?",
    "   Would you like to proceed?",
    "   ❯ 1. Yes, and use auto mode",
    "   ctrl+g to edit in VS Code · …plan.md · esc to cancel",
)


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(QUESTION, id="question"),
        pytest.param(QUESTIONS, id="questions"),
        pytest.param(PLAN, id="plan"),
    ],
)
def test_is_choice_screen(rows: tuple[str, ...]) -> None:
    """質問の選択と計画の承認を、選択待ちとみなす（正常系）。"""
    # 実行・検証
    assert claude_screen.is_choice_screen(_screen(*rows, visible=False)) is True


@pytest.mark.parametrize(
    "screen",
    [
        pytest.param(
            _screen(
                PANEL_BORDER,
                "  Select model",
                "  ❯ 1. Opus",
                "  enter to set · esc to cancel",
                visible=False,
            ),
            id="model",
        ),
        pytest.param(_screen(PANEL_BORDER, *MCP_LIST, visible=False), id="mcp"),
        pytest.param(
            _screen(
                BORDER,
                " Bash command",
                " Do you want to proceed?",
                " ❯ 1. Yes",
                " esc to cancel",
                visible=False,
            ),
            id="permission",
        ),
        pytest.param(
            _screen(
                "  Ask と Would you like to proceed? を含む会話",
                "  Showing detailed transcript",
                visible=False,
            ),
            id="transcript",
        ),
        pytest.param(
            _screen(*QUESTION, BORDER, "❯\xa0esc to cancel", BORDER, cursor_row=9),
            id="text_in_conversation",
        ),
        pytest.param(_screen(visible=False), id="blank"),
    ],
)
def test_is_choice_screen_when_other_screen(screen: PaneScreen) -> None:
    """利用者が開いた画面・許可の確認画面・入力欄のある画面は、選択待ちとみなさない（正常系）。"""
    # 実行・検証
    assert claude_screen.is_choice_screen(screen) is False
