"""AI Monitor の設定の mindstella の rule_indexes から docs/rules.yaml の行を削除し、モニターに読み直させる。"""

import difflib
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    # 前提確認: 引数は無しか --dry-run だけ
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    try:
        text = common.SETTINGS.read_text(encoding="utf-8")
        before = common.rule_indexes(text)
    except (OSError, RuntimeError) as error:
        return common.fail("前提確認", str(error))
    if common.KEPT not in before:
        return common.fail("前提確認", f"rule_indexes に {common.KEPT} がありません: {before}")
    lines = text.splitlines(keepends=True)
    count = lines.count(common.REMOVED_LINE)
    # 索引にあるのに行が 1 行に決まらない: 想定と違う記載のため止める
    if count > 1 or (count == 0 and common.REMOVED in before):
        return common.fail("前提確認", f"{common.REMOVED} の行が {count} 行あります")
    print("前提確認: ok")

    # 計画（--dry-run もここを通る）
    step = "rule_indexes の行の削除"
    planned = [line for line in lines if line != common.REMOVED_LINE]
    if count == 0:
        print(f"{step}: skipped")
    else:
        # 差分は変わる行の前後 1 行のみを出す
        name = str(common.SETTINGS)
        sys.stdout.writelines(difflib.unified_diff(lines, planned, name, name, n=1))
    if argv:
        if count:
            print(f"{step}: changed")
        print("設定の再読み込み: changed")
        return 0

    # 適用（検証 → 退避 → 置き換え → 再読み込み）
    try:
        if count:
            after = common.rule_indexes("".join(planned))
            if after != [index for index in before if index != common.REMOVED]:
                return common.fail("検証", f"書き換えた後の rule_indexes が想定と違います: {after}")
            print("検証: ok")
            print(f"バックアップ: {common.replace_settings(''.join(planned))}")
            print(f"{step}: changed")
        common.reload_monitor()
    except (OSError, RuntimeError) as error:
        return common.fail("設定の再読み込み", str(error))
    print("設定の再読み込み: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
