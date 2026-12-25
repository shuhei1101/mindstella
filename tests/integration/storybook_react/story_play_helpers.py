"""ストーリーの操作（`play`）の成否を確認する共通の関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from playwright.sync_api import Page

# ストーリーの操作が終わるまで待つ上限ミリ秒。
# 1 つの操作が続けて行う待ちの最大の回数 7 × 待ちの上限 40 秒（`.storybook-react/preview.tsx` の `STORY_WAIT_TIMEOUT_MS`）+ 余裕 20 秒。
# 余裕は、負荷が高い間に実測した、待ち以外の操作 7.7 秒と、操作の後のアニメーションの待ち 5.0 秒の合計より長い
PLAY_TIMEOUT_MS = 300_000

# ストーリーの描画と操作が終わったときの結果（`success`・`error`）を返却する。操作の例外では `error` にならない
STORY_STATUS_JS = "() => window.__STORYBOOK_ADDONS_CHANNEL__?.last('storyFinished')?.[0].status"

# ストーリーの操作で送出された例外のメッセージを返却する。例外が無ければ `null` を返却する
PLAY_ERROR_JS = "() => window.__STORYBOOK_ADDONS_CHANNEL__.last('playFunctionThrewException')?.[0].message ?? null"


def assert_play_succeeded(page: Page) -> None:
    """開いたストーリーの操作が終わるまで待ち、例外なく成功したことを確認する。"""
    status = page.wait_for_function(STORY_STATUS_JS, timeout=PLAY_TIMEOUT_MS)
    error = cast("object", page.evaluate(PLAY_ERROR_JS))
    assert error is None, f"ストーリーの操作が失敗しました: {error}"
    assert cast("object", status.json_value()) == "success"
