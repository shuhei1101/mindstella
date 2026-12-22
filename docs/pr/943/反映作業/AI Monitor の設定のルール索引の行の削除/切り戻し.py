"""AI Monitor の設定の mindstella の rule_indexes に docs/rules.yaml の行を戻し、モニターに読み直させる。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """残した索引の行の直後に、削除した行を戻す。"""
    step = "rule_indexes の行の戻し"
    # 索引のファイルが無い間に行を戻すと、設定の読み込みが失敗する
    if not Path(common.REMOVED).is_file():
        return common.fail(step, f"{common.REMOVED} がありません")
    try:
        text = common.SETTINGS.read_text(encoding="utf-8")
        if common.REMOVED in common.rule_indexes(text):
            print(f"{step}: skipped")
        else:
            if text.count(common.KEPT_LINE) != 1:
                return common.fail(step, f"{common.KEPT} の行が 1 行に決まりません")
            planned = text.replace(common.KEPT_LINE, common.KEPT_LINE + common.REMOVED_LINE)
            print(f"バックアップ: {common.replace_settings(planned)}")
            print(f"{step}: changed")
        common.reload_monitor()
    except (OSError, RuntimeError) as error:
        return common.fail(step, str(error))
    print("設定の再読み込み: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
