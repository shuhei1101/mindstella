"""確認用の glob を追加する直コミットと、元へ戻す直コミットを 1 回ずつ行う。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

ADD_STEP = "確認用の glob の追加の直コミット"
RESTORE_STEP = "確認用の glob の削除の直コミット"


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    # 前提確認: 引数は無しか --dry-run だけ
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    if not common.CONFIG.is_file():
        return common.fail("前提確認", f"{common.CONFIG} がありません")
    # マージした変更が develop のワークツリーへ入っていない
    if common.KIND not in common.allowed_kinds():
        return common.fail(
            "前提確認", f"{common.CONFIG} の direct_commit.kinds に {common.KIND} がありません"
        )
    try:
        entry_id, version, present = common.fetch_entry()
        commits = common.direct_commits()
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    print("前提確認: ok")

    # 計画: 追加は、glob が残っているか追加の直コミットがあれば済んでいる
    added = present or common.ADD_MESSAGE in commits
    restored = added and not present
    print(f"対象: {entry_id}（version {version}）の paths に {common.PROBE_GLOB}")
    if argv:
        return _plan(added=added, restored=restored)

    # 適用: 追加 → 削除。それぞれ、試行の前に適用済みかを判定する
    if added:
        print(f"{ADD_STEP}: skipped")
    elif (code := _apply(ADD_STEP, present=True)) != 0:
        return code
    if restored:
        print(f"{RESTORE_STEP}: skipped")
        return 0
    return _apply(RESTORE_STEP, present=False)


def _plan(*, added: bool, restored: bool) -> int:
    """書き込まずに結果の行を出す。最初の直コミットは write_docs の dry_run で検査する。"""
    step = RESTORE_STEP if added else ADD_STEP
    if not restored:
        try:
            common.write_probe(present=not added, dry_run=True)
        except RuntimeError as error:
            return common.fail(step, str(error))
    print(f"{ADD_STEP}: {'skipped' if added else 'changed'}")
    print(f"{RESTORE_STEP}: {'skipped' if restored else 'changed'}")
    return 0


def _apply(step: str, *, present: bool) -> int:
    """直コミットを 1 回行い、結果の行を出す。"""
    try:
        written = common.write_probe(present=present)
    except RuntimeError as error:
        return common.fail(step, str(error))
    print(f"{step}: {'changed' if written else 'skipped'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
