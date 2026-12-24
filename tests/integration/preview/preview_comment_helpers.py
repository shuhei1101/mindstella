"""コメントの画面の結合テストが共有する値と、選択・記録の読み取りの関数。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import yaml
from playwright.sync_api import Page, Route
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from json_values import as_dict, as_dicts
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "BAND_COUNT",
    "BAND_RESULT",
    "CHECK_ALL",
    "COMMENTS_BUTTON",
    "COMMENTS_PANEL",
    "DETAIL_FORM",
    "DETAIL_MESSAGE",
    "DETAIL_TEXTAREA",
    "DRAFT_WAIT_MS",
    "FREE_FORM",
    "FREE_TEXTAREA",
    "PANEL_REVIEW",
    "PILL",
    "PILL_GAP_PX",
    "PILL_OFFSET_JS",
    "PILL_SIZE_PX",
    "REVIEW_ENTRY",
    "REVIEW_HEAD",
    "ROW_CORNER_GAPS_JS",
    "ROW_CORNER_TOLERANCE_PX",
    "SCROLL_TEXT_TO_TOP_JS",
    "THREAD_ROWS",
    "THREE_LINE_BODY",
    "UPDATE_TIMEOUT_MS",
    "free_comment",
    "fulfill_problem",
    "open_list",
    "open_review",
    "open_thread",
    "read_workspace_yaml",
    "reopen_review",
    "review_row",
    "select_text",
    "select_text_for_pill",
    "thread_row",
    "wait_thread_seen",
    "wait_until_focused",
]

# 3 行の段落を持つ資料の本文（2 行目が選ぶ文）
THREE_LINE_BODY = "最初の文\n言い換えたい文\n最後の文\n"

# 書き換えや送信の結果が画面に出るまで待つ上限ミリ秒
UPDATE_TIMEOUT_MS = 10_000

# 書き込みかけを保つ待ち（画面の `DRAFT_SAVE_DELAY_MS`）を過ぎるまで待つミリ秒
DRAFT_WAIT_MS = 1_200

# 既読になるのを待つ間に、threads.yaml を再読み込みする間隔ミリ秒
SEEN_POLL_MS = 100

# トップバーのコメントのボタンと、コメントの一覧のパネル
COMMENTS_BUTTON = "header.topbar button.comments-btn"
COMMENTS_PANEL = "aside.comments-panel"

# 詳細パネルの下端のコメントの入力とその入力欄・結果
DETAIL_FORM = "aside.panel form.send"
DETAIL_TEXTAREA = "aside.panel form.send textarea"
DETAIL_MESSAGE = "aside.panel form.send .send-msg"

# コメントの一覧の下端の、項目を指さないコメントの入力とその入力欄
FREE_FORM = f"{COMMENTS_PANEL} .comments-free form.send"
FREE_TEXTAREA = f"{FREE_FORM} textarea"

# 詳細パネルの「レビュー中のコメント」のセクション
PANEL_REVIEW = "aside.panel .d-review"

# 選んだ箇所のコメントの起点
PILL = "button.selection-comment"

# 起点と選んだ範囲との間の空きと、起点の幅と高さ（px）
PILL_GAP_PX = 6
PILL_SIZE_PX = 32

# 今の選択の始まりの行・末尾の行の矩形と起点の矩形の位置関係を返却する（above_gap は始まりの上端と起点の下端の差、below_gap は起点の上端と末尾の下端の差）
PILL_OFFSET_JS = """() => {
    const rects = getSelection().getRangeAt(0).getClientRects();
    const first = rects[0];
    const last = rects[rects.length - 1];
    const pill = document.querySelector('button.selection-comment').getBoundingClientRect();
    return {
        above_gap: first.top - pill.bottom,
        below_gap: pill.top - last.bottom,
        first_left_offset: pill.left - first.left,
        last_left_offset: pill.left - last.left,
        width: pill.width,
        height: pill.height,
    };
}"""

# 本文のスクロール領域を、文を含む段落の上端がスクロール領域の上端に来るまでスクロールする
SCROLL_TEXT_TO_TOP_JS = """([scroller, text]) => {
    const body = document.querySelector(scroller);
    const target = [...body.querySelectorAll('p')].find(p => p.textContent.includes(text));
    body.scrollTop += target.getBoundingClientRect().top - body.getBoundingClientRect().top;
}"""

# コメントの一覧の見出しのバーの「レビュー中」の起点と、レビュー中の書き込みの画面の見出し
REVIEW_ENTRY = f"{COMMENTS_PANEL} .comments-head button.review-entry"
REVIEW_HEAD = f"{COMMENTS_PANEL} .review-head"

# 行の右上の操作が、行の右上の隅から離れてよい上限（px）
ROW_CORNER_TOLERANCE_PX = 24

# パネルの動きが終わってから、行の右上の隅と「修正」「削除」の組の隅との隙間（px）を返却する
ROW_CORNER_GAPS_JS = """async (selector) => {
    await Promise.all(document.getAnimations().map(animation => animation.finished));
    const row = document.querySelector(selector).getBoundingClientRect();
    const actions = document.querySelector(`${selector} .row-actions`).getBoundingClientRect();
    return { right: row.right - actions.right, top: actions.top - row.top };
}"""

# スレッドの一覧の行
THREAD_ROWS = f"{COMMENTS_PANEL} ul.th-list > li"

# レビュー中の書き込みの画面の送信するバーの要素
CHECK_ALL = f"{COMMENTS_PANEL} .send-band label.legend-all-check input"
BAND_COUNT = f"{COMMENTS_PANEL} .send-band .send-count"
BAND_RESULT = f"{COMMENTS_PANEL} .send-band .send-msg"

# 選んだ後に起点が出るまで待つ 1 回のミリ秒と、選び直す回数の上限（描き直しで選択が解除されても選び直す）
PILL_WAIT_MS = 2_000
PILL_SELECT_ATTEMPTS = 5

# 要素の中の文を、始まりから終わりまで選ぶ
SELECT_TEXT_SCRIPT = """([selector, text]) => {
  const root = document.querySelector(selector);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const at = node.textContent.indexOf(text);
    if (at >= 0) {
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + text.length);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      return true;
    }
  }
  return false;
}"""


def select_text(page: Page, selector: str, text: str) -> None:
    """要素の中の文を選ぶ。文が見つからなければ例外にする。"""
    found = cast("object", page.evaluate(SELECT_TEXT_SCRIPT, [selector, text]))
    if found is not True:
        msg = f"{selector} の中に選ぶ文がありません: {text}"
        raise AssertionError(msg)


def select_text_for_pill(page: Page, selector: str, text: str) -> None:
    """要素の中の文を選び、選んだ箇所のコメントの起点が出るまで待つ。画面の描き直しで選択が解除されたときは選び直す。"""
    for _ in range(PILL_SELECT_ATTEMPTS):
        select_text(page, selector, text)
        try:
            page.wait_for_selector(PILL, timeout=PILL_WAIT_MS)
        except PlaywrightTimeoutError:
            continue
        return
    msg = f"選んだ後に入口が出ませんでした: {selector} / {text}"
    raise AssertionError(msg)


def fulfill_problem(route: Route, status: int, detail: str) -> None:
    """要求に、理由つきのエラー（`application/problem+json`、RFC 9457）で回答する。"""
    problem = {"type": "about:blank", "title": "error", "status": status, "detail": detail}
    route.fulfill(
        status=status,
        content_type="application/problem+json",
        body=json.dumps(problem, ensure_ascii=False),
    )


def review_row(host: str, comment_id: str) -> str:
    """host（パネル・全画面・コメントの一覧）の中の、コメントの行の選択子を返却する。"""
    return f"{host} li[data-comment='{comment_id}']"


def wait_until_focused(page: Page, selector: str) -> None:
    """selector に該当する要素へフォーカスが移るのを待つ。"""
    page.wait_for_function(
        "selector => document.activeElement === document.querySelector(selector)",
        arg=selector,
        timeout=UPDATE_TIMEOUT_MS,
    )


def read_workspace_yaml(root: Path, name: str) -> dict[str, object]:
    """ワークスペースの YAML を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / name).read_text(encoding="utf-8"))))


def wait_thread_seen(page: Page, root: Path, thread_id: str) -> None:
    """threads.yaml のスレッドの全ての書き込みが利用者の既読になるのを待つ。"""
    for _ in range(UPDATE_TIMEOUT_MS // SEEN_POLL_MS):
        thread = next(item for item in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"]) if item["id"] == thread_id)
        if all(post["seen"] for post in as_dicts(as_dict(thread)["posts"])):
            return
        page.wait_for_timeout(SEEN_POLL_MS)
    msg = f"{thread_id} が既読になりません"
    raise AssertionError(msg)


def free_comment(comment: dict[str, object]) -> dict[str, object]:
    """向けた項目のキーを持たない（項目を指さない）コメントにする。"""
    return {key: value for key, value in comment.items() if key != "target"}


def open_list(page: Page) -> None:
    """トップバーのコメントのボタンで一覧（スレッドの一覧の画面）を開き、開くのを待つ。"""
    page.click(COMMENTS_BUTTON)
    page.wait_for_selector(f"{COMMENTS_PANEL}.open")


def open_review(page: Page) -> None:
    """一覧を開き、見出しのバーの「レビュー中」でレビュー中の書き込みの画面へ切り替える。"""
    open_list(page)
    page.click(REVIEW_ENTRY)
    page.wait_for_selector(REVIEW_HEAD)


def reopen_review(page: Page) -> None:
    """レビュー中の書き込みの画面で閉じた一覧を開き直し、閉じる前のレビュー中の書き込みの画面に戻るのを待つ。"""
    open_list(page)
    page.wait_for_selector(REVIEW_HEAD)


def thread_row(thread_id: str) -> str:
    """スレッドの一覧の中の、スレッドの行の選択子を返却する（まだ送信していない新規のスレッドは `new:{コメントの ID}`）。"""
    return f"{COMMENTS_PANEL} ul.th-list > li:has(> button[data-focus='thread:{thread_id}'])"


def open_thread(page: Page, thread_id: str) -> None:
    """一覧を開き、スレッドの行を押してスレッドの画面へ切り替える。"""
    open_list(page)
    page.click(f"{thread_row(thread_id)} button.th-open")
    page.wait_for_selector(f"{COMMENTS_PANEL} .th-head h3.th-heading")
