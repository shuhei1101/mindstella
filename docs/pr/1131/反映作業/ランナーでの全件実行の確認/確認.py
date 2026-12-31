"""起動した全ての実行の完了を待ち、結論と skip の件数を観測する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/ランナーでの全件実行の確認/確認.py
"""

from __future__ import annotations

import re
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

# 起動から完了までの上限（秒）。ジョブ test の上限（70 分）に、ランナーの割り当てを待つ 5 分を加えた値
LIMIT_SEC = 4500
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def wait(run_id: str, deadline: float) -> str:
    """実行の完了を待ち、結論を返却する。上限を過ぎれば、最後の状態を持つ `RuntimeError`。"""
    while True:
        status, _, conclusion = common.gh(
            "run", "view", run_id, "--repo", common.REPO, "--json", "status,conclusion", "--jq", '.status + " " + .conclusion'
        ).partition(" ")
        if status == "completed":
            return conclusion
        if time.monotonic() > deadline:
            message = f"実行 {run_id} が {LIMIT_SEC} 秒で終わりません（{status}）"
            raise RuntimeError(message)
        time.sleep(common.POLL_SEC)


def skipped(run_id: str) -> int:
    """成果物の test.log の集計の行から、skip の件数の合計を返却する。集計の行が無ければ `RuntimeError`。"""
    with tempfile.TemporaryDirectory() as folder:
        common.gh("run", "download", run_id, "--repo", common.REPO, "-n", "test-log", "-D", folder, retry=False)
        text = ANSI.sub("", (Path(folder) / "test.log").read_text(encoding="utf-8"))
    # pytest は「= 1 passed, 2 skipped in 3s =」、Vitest は「Tests  1 passed | 2 skipped (3)」
    summaries = re.findall(r"^=+ .*\d+ passed.* in .*=+$|^\s*Tests\s+.*\d+ passed.*$", text, re.MULTILINE)
    if not summaries:
        message = f"実行 {run_id} の test.log に集計の行がありません"
        raise RuntimeError(message)
    return sum(int(count) for line in summaries for count in re.findall(r"(\d+) skipped", line))


def main() -> int:
    """層ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    recorded = common.runs()
    failed = 0
    deadline = time.monotonic() + LIMIT_SEC
    for layer, expected in common.LAYERS.items():
        if layer not in recorded:
            failed |= common.fail(layer, "起動の記録がありません")
            continue
        run_id = recorded[layer]
        try:
            conclusion = wait(run_id, deadline)
            count = skipped(run_id) if conclusion == "success" else -1
        except RuntimeError as error:
            failed |= common.fail(layer, str(error))
            continue
        matched = conclusion == "success" and count == expected
        print(f"{layer}: {'ok' if matched else 'failed'}（actions/runs/{run_id} {conclusion}・skip {count} 件、期待値 {expected} 件）")
        failed |= not matched
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
