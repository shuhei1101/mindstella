"""tmux のペインの描画とカーソルから、Claude Code の画面の状態を判別する。

文字列のみを扱い、tmux を呼ばない。
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Literal

# 描画の前に `display-message -p` で出力する 1 行の書式（カーソルの表示・カーソルの行・モードの途中か）
PANE_STATE_FORMAT = "#{cursor_flag} #{cursor_y} #{pane_in_mode}"

# 行頭に枠線の文字がこの数以上続く行を枠線とみなす
BORDER_MIN_RUN = 10

# `/mcp` の管理画面が持つ見出しの行（サーバーの一覧と、サーバーの詳細）
MCP_SCREEN_TITLES = ("MCP servers", "MCP server")

# 応答中だけ、入力欄より下に出る案内の文
INTERRUPT_HINT = "esc to interrupt"

# 入力欄の状態（空・前の通知が残っている・起動メッセージが残っている・再開の文が残っている・利用者の書きかけの文がある・入力欄が無い）
BoxState = Literal["empty", "notice", "first_message", "resume_message", "draft", "dialog"]

# 選択を求める画面の、最後の行の案内
_CANCEL_HINT = "esc to cancel"

# 質問の選択の画面が、枠線の直後に描く見出しの頭と、計画の承認の画面が描く問い
_QUESTION_HEADING = re.compile(r"\s*Ask\s")
_PLAN_QUESTION = "Would you like to proceed?"

# 応答中の行（`✻ Mustering… (5s)`。応答が終わった後の行は `…` を持たない）
_RESPONDING_ROW = re.compile(r"^[·✢✳✶✻✽*] .*?…(?:\s*$| \()")

# 複数行の貼り付けを省略した表示（改行の数を持つ）
_PASTED_TEXT = re.compile(r"\[Pasted text #\d+ \+(\d+) lines\]")

# 状態の行が持つ値の数
_STATE_VALUES = 3

# 入力欄の先頭の行の頭
_PROMPT_MARK = "❯"

# 入力欄の枠線（本文が収まらないと `─── ↑ 4 more ───` の形になる）と、管理画面の枠線
_INPUT_BORDER = re.compile(rf"^─{{{BORDER_MIN_RUN},}}|^─+ [↑↓] \d+ more ─")
_SCROLLED_BORDER = re.compile(r"^─+ ↑ \d+ more ─")
_PANEL_BORDER = re.compile(rf"^▔{{{BORDER_MIN_RUN},}}")

# 端末の制御の列（引数を持つ CSI・OSC）
_ESCAPE = re.compile(r"\x1b\[(?P<args>[0-9;:?]*)[ -/]*(?P<final>[@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

# 文字の装飾（SGR）の番号: 薄い文字にする・解除する・続く引数で色を指定する
_FAINT = "2"
_FAINT_RESETS = ("", "0", "22")
_COLOR_STARTS = ("38", "48", "58")

# 色の指定の種類 → 種類の後ろに続く引数の数
_COLOR_ARGS = {"5": 1, "2": 3}


@dataclass(frozen=True, slots=True, kw_only=True)
class PaneScreen:
    """ペインの描画の行と、カーソルとモードの状態。"""

    # 装飾を除いた描画の行（上から）
    rows: tuple[str, ...]
    # rows から薄い文字を空白に置き換えた行（Claude Code は入力の候補を薄い文字で描く）
    typed_rows: tuple[str, ...]
    cursor_visible: bool
    # カーソルの行（rows の添字）
    cursor_row: int
    # コピーモードなど、tmux のモードの途中か
    in_mode: bool


def parse_screen(output: str) -> PaneScreen:
    """`PANE_STATE_FORMAT` の 1 行に、装飾つきの描画が続く文字列を読み込む。"""
    state, _, drawn = output.partition("\n")
    values = state.split()
    if len(values) != _STATE_VALUES or not all(value.isdigit() for value in values):
        msg = f"ペインの状態を読み込めません: {state}"
        raise ValueError(msg)
    plain: list[str] = []
    typed: list[str] = []
    faint = False
    position = 0
    # 制御の列で区切り、間の文字を、その時点の装飾で集める（装飾は改行の後も続く）
    for match in _ESCAPE.finditer(drawn):
        text = drawn[position : match.start()]
        plain.append(text)
        typed.append(_blank(text) if faint else text)
        position = match.end()
        # SGR: 薄い文字の状態を更新する。ほかの制御の列は捨てる
        if match["final"] == "m":
            faint = _next_faint(match["args"], faint=faint)
    rest = drawn[position:]
    plain.append(rest)
    typed.append(_blank(rest) if faint else rest)
    return PaneScreen(
        rows=tuple("".join(plain).split("\n")),
        typed_rows=tuple("".join(typed).split("\n")),
        cursor_visible=values[0] != "0",
        cursor_row=int(values[1]),
        in_mode=values[2] != "0",
    )


def _blank(text: str) -> str:
    """改行を残し、ほかの文字を空白に置き換える。"""
    return re.sub(r"[^\n]", " ", text)


def _next_faint(raw: str, *, faint: bool) -> bool:
    """SGR の引数を順に適用した後に、薄い文字かを返却する。"""
    args = iter(raw.split(";"))
    for arg in args:
        # 色の指定: 種類と、種類ごとの数の引数を読み飛ばす
        if arg in _COLOR_STARTS:
            for _ in range(_COLOR_ARGS.get(next(args, ""), 0)):
                next(args, None)
        elif arg == _FAINT:
            faint = True
        elif arg in _FAINT_RESETS:
            faint = False
    return faint


def input_box(screen: PaneScreen) -> tuple[int, int] | None:
    """前面にある入力欄の、先頭の行と下の枠線の行を返却する。前面に無ければ None。"""
    # 管理画面と選択を求める画面は、カーソルを隠す
    if not screen.cursor_visible:
        return None
    rows = screen.rows
    for top in range(1, len(rows)):
        above = rows[top - 1]
        # 枠線の直後が `❯` の行か、上へ続きがある枠線の直後の行のみを、入力欄の先頭とみなす
        starts = _INPUT_BORDER.match(above) and rows[top].startswith(_PROMPT_MARK)
        if not starts and not _SCROLLED_BORDER.match(above):
            continue
        bottom = next((row for row in range(top + 1, len(rows)) if _INPUT_BORDER.match(rows[row])), None)
        if bottom is not None and top <= screen.cursor_row < bottom:
            return top, bottom
    return None


def typed_text(screen: PaneScreen, box: tuple[int, int]) -> str:
    """入力欄にある、薄い文字でない文字を返却する。無ければ空文字。"""
    top, bottom = box
    return "\n".join(screen.typed_rows[top:bottom]).removeprefix(_PROMPT_MARK).strip()


def row_above_input(screen: PaneScreen) -> str:
    """入力欄の上の枠線の直前の行（応答の途中の通知が出る行）を返却する。無ければ空文字。"""
    box = input_box(screen)
    # 入力欄が無いか、枠線より上に行が無い（先頭の行の 1 つ上が枠線、2 つ上が通知の行）
    if box is None or box[0] < 2:  # noqa: PLR2004 枠線と通知の 2 行
        return ""
    return screen.rows[box[0] - 2].strip()


def mcp_panel(screen: PaneScreen) -> tuple[str, ...] | None:
    """`/mcp` の管理画面が前面に出ていれば、その行を返却する。出ていなければ None。"""
    # 入力欄が前面にある: 会話の表示に見出しと同じ文字があっても、管理画面とみなさない
    if input_box(screen) is not None:
        return None
    borders = [row for row, text in enumerate(screen.rows) if _PANEL_BORDER.match(text)]
    if not borders:
        return None
    panel = tuple(text.strip() for text in screen.rows[borders[-1] + 1 :])
    return panel if any(title in panel for title in MCP_SCREEN_TITLES) else None


def is_choice_screen(screen: PaneScreen) -> bool:
    """質問の選択か計画の承認の画面で、利用者の選択を待っているかを返却する。許可の確認画面と、利用者が開いた画面は偽。"""
    rows = screen.rows
    last = next((row for row in reversed(rows) if row.strip()), "")
    if screen.cursor_visible or _CANCEL_HINT not in last:
        return False
    asks = any(
        _INPUT_BORDER.match(above) and _QUESTION_HEADING.match(row)
        for above, row in itertools.pairwise(rows)
    )
    return asks or any(row.strip() == _PLAN_QUESTION for row in rows)


def is_responding(screen: PaneScreen) -> bool | None:
    """応答中の表示があるかを返却する。入力欄が無ければ None。"""
    box = input_box(screen)
    if box is None:
        return None
    top, bottom = box
    # 入力欄より下の案内（入力欄に文字がある間と、幅が狭い場合は出ない）
    if any(INTERRUPT_HINT in row for row in screen.rows[bottom + 1 :]):
        return True
    # 入力欄の上の枠線から上へたどる。会話の本文・タスクの一覧・ヒントは空白で始まる
    for row in reversed(screen.rows[: top - 1]):
        if row and not row[0].isspace():
            return _RESPONDING_ROW.match(row) is not None
    return False


def pasted_newlines(text: str) -> int | None:
    """入力欄の文字が、省略された貼り付けの表示 1 つだけなら、貼った文字列の改行の数を返却する。"""
    match = _PASTED_TEXT.fullmatch(text)
    return None if match is None else int(match[1])
