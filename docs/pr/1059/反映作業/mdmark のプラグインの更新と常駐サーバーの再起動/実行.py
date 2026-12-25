"""TAG を含まない範囲の mdmark のプラグインを更新し、TAG を含まないコードで動く常駐サーバーを再起動する。"""

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DROP_IN, MARKETPLACE, PLUGIN, PROJECT_DIR, RECORD, SCOPES, SERVICE, TAG, contains_tag, plugin_entry, restart_server, run, server_commit  # noqa: E402


def apply(scopes: list[str], *, restart: bool) -> None:
    """適用の前の値を記録してから、対象の範囲を更新し、常駐サーバーを再起動する。"""
    # 再実行の時は、始めの適用の前の値を保つ
    if not RECORD.exists():
        before = {"plugins": {scope: plugin_entry(scope) for scope in scopes}, "server_commit": server_commit() if restart else None}
        RECORD.write_text(json.dumps(before, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if scopes:
        run("claude", "plugin", "marketplace", "update", MARKETPLACE, cwd=PROJECT_DIR)
    for scope in scopes:
        run("claude", "plugin", "update", PLUGIN, "--scope", scope, cwd=PROJECT_DIR)
        commit = str(plugin_entry(scope)["gitCommitSha"])
        if not contains_tag(commit):
            raise RuntimeError(f"更新した後の {scope} の範囲の {commit} が {TAG} を含みません")
        print(f"プラグイン（{scope}）: changed（{commit}）")
    if restart:
        DROP_IN.unlink(missing_ok=True)
        commit = restart_server()
        if not contains_tag(commit):
            raise RuntimeError(f"再起動した後の {SERVICE} の {commit} が {TAG} を含みません")
        print(f"常駐サーバーの再起動: changed（{commit}）")


def main(argv: list[str]) -> int:
    """前提確認・計画・適用の順に実行する。"""
    if argv not in ([], ["--dry-run"]):
        print(f"前提確認: failed\n受け付けない引数: {argv}")
        return 1
    try:
        commits = {scope: str(plugin_entry(scope)["gitCommitSha"]) for scope in SCOPES}
        current = server_commit()
        scopes = [scope for scope, commit in commits.items() if not contains_tag(commit)]
        restart = not contains_tag(current)
        print("前提確認: ok")
        for scope, commit in commits.items():
            print(f"プラグイン（{scope}）の今の commit: {commit}（{TAG} を{'含まない' if scope in scopes else '含む'}）")
        print(f"{SERVICE} の稼働中の commit: {current}（{TAG} を{'含まない' if restart else '含む'}）")
        for scope in SCOPES:
            if scope not in scopes:
                print(f"プラグイン（{scope}）: skipped")
            elif argv:
                print(f"プラグイン（{scope}）: changed")
        if not restart:
            print("常駐サーバーの再起動: skipped")
        elif argv:
            print("常駐サーバーの再起動: changed")
        if not argv and (scopes or restart):
            apply(scopes, restart=restart)
    except (RuntimeError, OSError, KeyError, ValueError) as error:
        print(f"適用: failed\n{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
