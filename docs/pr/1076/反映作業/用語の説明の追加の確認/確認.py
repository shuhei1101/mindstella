"""用語の説明の追加の確認: alias-inject が参照する設定と用語集を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1076/反映作業/用語の説明の追加の確認/確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """alias-inject の設定 → 配信の設定 → 用語集の順にたどり、用語の説明があるかを確認する。"""
    common.enter_venv()
    import yaml

    settings = yaml.safe_load(common.ALIAS_SETTINGS.read_text(encoding="utf-8"))
    configs = [entry["config"] for entry in settings["global"]["repositories"]]
    if str(common.DELIVERY) not in configs:
        print("alias-inject の設定: failed")
        print(f"{common.ALIAS_SETTINGS} に {common.DELIVERY} がありません", file=sys.stderr)
        return 1
    print("alias-inject の設定: ok")
    documents = yaml.safe_load(common.DELIVERY.read_text(encoding="utf-8"))["documents"]
    rows = [row for row in documents if row.get("alias_type") == "term"]
    if not rows:
        print("用語集の配信: failed")
        print(f"{common.DELIVERY} に alias_type が term の行がありません", file=sys.stderr)
        return 1
    print("用語集の配信: ok")
    described: dict[str, str] = {}
    for row in rows:
        for pattern in row["paths"]:
            for path in sorted(common.DEVELOP.glob(pattern)):
                if path.name not in row.get("exclude", []):
                    data = yaml.safe_load(path.read_text(encoding="utf-8"))
                    described |= {term["name"]: term.get("description") or "" for term in data[row["records"]]}
    if missing := [term for term in common.TERMS if not described.get(term)]:
        print("用語の説明: failed")
        print(f"説明がありません: {', '.join(missing)}", file=sys.stderr)
        return 1
    print(f"用語の説明: ok（{len(described)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
