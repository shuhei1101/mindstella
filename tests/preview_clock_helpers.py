"""プレビューのテストが共有する、ブラウザの時刻を止めるスクリプトと、固定する日時。"""

from __future__ import annotations

__all__ = ["DATED_ITEMS_TODAY", "FREEZE_PERFORMANCE_NOW_JS"]

# 作成日時・更新日時が 2026 年の項目の表示を確認する場合に、`page.clock.set_fixed_time` で固定する日時。
# 今年でない日時には年が付くため、固定しないと年が変わった時点で表示が変わる
DATED_ITEMS_TODAY = "2026-11-24T03:00:00+00:00"

# `performance.now()` を適用した時刻で止めるスクリプト。開く前は `page.add_init_script`、開いた後は `page.evaluate` で適用する。
# 単語の差分の打ち切り時刻（行の差分を呼ぶ直前の時刻 + `LINE_DIFF_TIMEOUT_MS`）が、その間の描画にかかった時間で過ぎないようにする
FREEZE_PERFORMANCE_NOW_JS = """{
    const frozen = performance.now();
    performance.now = () => frozen;
}"""
