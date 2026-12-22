"""リモートの develop に 2 件の直コミットがあり、索引の内容が元に戻っているかを観測する。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """観測した値を出し、どれかが合わなければ 1 を返却する。"""
    try:
        commits = common.direct_commits()
        added = commits.get(common.ADD_MESSAGE)
        restored = commits.get(common.RESTORE_MESSAGE)
        for name, commit in (("追加", added), ("削除", restored)):
            print(f"{name}の直コミット: {'ok' if commit else 'failed'}（{commit and commit[0]}）")
        if added is None or restored is None:
            return 1
        # 追加の直前（追加の親）と、削除の直コミットの時点を比べる
        same = common.index_at(added[1]) == common.index_at(restored[0])
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    print(f"索引の内容: {'ok' if same else 'failed'}（{added[1]} と {restored[0]} を比較）")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
