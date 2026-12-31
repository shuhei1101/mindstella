"""develop に入った workflow を、実行場所が runner の層ごとに手動で起動し、実行の ID を記録する。完了は待たない。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/ランナーでの全件実行の確認/実行.py [--dry-run]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

RUN_URL = re.compile(r"/actions/runs/(\d+)")


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    try:
        exists = common.workflow_exists()
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    if not exists:
        if not argv:
            return common.fail("前提確認", f"{common.WORKFLOW} が {common.BRANCH} にありません")
        print(f"workflow の登録: missing（{common.WORKFLOW} が {common.BRANCH} に無い。マージで満たされる）")
    print("前提確認: ok")

    recorded = common.runs()
    for layer in common.LAYERS:
        if layer in recorded:
            print(f"{layer} の起動: skipped（{recorded[layer]}）")
            continue
        args = ("workflow", "run", common.WORKFLOW, "--repo", common.REPO, "--ref", common.BRANCH, "-f", f"layer={layer}")
        if argv:
            print(f"gh {' '.join(args)}\n{layer} の起動: changed")
            continue
        try:
            output = common.gh(*args, retry=False)
        except RuntimeError as error:
            return common.fail(f"{layer} の起動", str(error))
        found = RUN_URL.search(output)
        if found is None:
            return common.fail(f"{layer} の起動", f"実行の URL がありません: {output}")
        recorded[layer] = found[1]
        common.save(recorded)
        print(f"{layer} の起動: changed（https://github.com/{common.REPO}/actions/runs/{found[1]}）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
