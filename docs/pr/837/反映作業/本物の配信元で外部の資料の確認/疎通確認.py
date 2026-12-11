"""本物の配信元で外部の資料の確認: 触る対象に読み取りだけでつながるかを確認する。"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、failed があれば 1 を返却する。"""
    failed = False
    # 作業ディレクトリの常駐サーバーが外部の資料のツールを持つか
    if common.SERVER_SCRIPT.is_file() and "register_external_doc" in common.SERVER_SCRIPT.read_text(encoding="utf-8"):
        print("作業ディレクトリの常駐サーバー: ok")
    else:
        print("作業ディレクトリの常駐サーバー: failed")
        print(f"{common.SERVER_SCRIPT} に register_external_doc がありません（作業 PR の worktree の直下で叩く）")
        return 1
    # MCP のクライアント
    try:
        import mcp  # noqa: F401

        print("MCP のクライアント: ok")
    except ImportError as error:
        print("MCP のクライアント: failed")
        print(f"import mcp: {error}")
        failed = True
    project_index = common.import_modules()
    # project-index の文書の一覧と本文
    try:
        row = common.find_row(project_index)
        body = common.read_body(project_index)
    except project_index.ProjectIndexError as error:
        print("project-index の文書の取得: failed")
        print(f"GET /sources/{common.SOURCE}/docs?ref={common.REF}: {error}")
        return 1
    if row is None:
        print("project-index の文書の取得: failed")
        print(f"{common.SOURCE} の {common.REF} の文書の一覧に {common.DOC_PATH} がありません")
        return 1
    print("project-index の文書の取得: ok")
    # 直コミットの検査（書き換えない）
    refused = common.write_body(project_index, body, "check", dry_run=True)
    if refused is None:
        print("直コミットの検査: ok")
    else:
        print("直コミットの検査: failed")
        print(refused)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
