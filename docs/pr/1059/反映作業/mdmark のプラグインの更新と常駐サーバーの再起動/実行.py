"""TAG を含まない範囲の mdmark のプラグインを更新し、TAG を含まないコードで動くか停止中の常駐サーバーを再起動する。"""

import json
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    DROP_IN,
    MARKETPLACE,
    NETWORK_BUDGET_SECONDS,
    PLUGIN,
    PROJECT_DIR,
    RECORD,
    SCOPES,
    SERVICE,
    TAG,
    contains_tag,
    main_pid,
    package_commit,
    plugin_entry,
    restart_server,
    revision_of,
    run_network,
    running_version,
)


def updated(scope: str) -> bool:
    """指定した範囲のプラグインが TAG を含むかを返却する。"""
    return contains_tag(str(plugin_entry(scope)["gitCommitSha"]))


def record_before(scopes: list[str], *, restart: bool, version: str | None) -> None:
    """適用の前の値を記録する。再実行の時は、始めの適用の前の値を保つ。"""
    if RECORD.exists():
        return
    # 停止中に適用を始めた場合は、戻す先が無いため None にする
    server = {"version": version, "commit": package_commit(version)} if restart and version is not None else None
    before = {"plugins": {scope: plugin_entry(scope) for scope in scopes}, "server": server}
    RECORD.write_text(json.dumps(before, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def apply(scopes: list[str], *, restart: bool) -> None:
    """対象の範囲を更新し、常駐サーバーを再起動する。"""
    deadline = time.monotonic() + NETWORK_BUDGET_SECONDS
    if scopes:
        run_network("claude", "plugin", "marketplace", "update", MARKETPLACE, deadline=deadline, cwd=PROJECT_DIR)
    for scope in scopes:
        run_network("claude", "plugin", "update", PLUGIN, "--scope", scope, deadline=deadline, cwd=PROJECT_DIR, applied=lambda scope=scope: updated(scope))
        commit = plugin_entry(scope)["gitCommitSha"]
        if not updated(scope):
            raise RuntimeError(f"更新した後の {scope} の範囲の {commit} が {TAG} を含みません")
        print(f"プラグイン（{scope}）: changed（{commit}）", flush=True)
    if restart:
        DROP_IN.unlink(missing_ok=True)
        version = restart_server()
        if not contains_tag(revision_of(version)):
            raise RuntimeError(f"再起動した後の {SERVICE} の {version} が {TAG} を含みません")
        print(f"常駐サーバーの再起動: changed（{version}）")


def main(argv: list[str]) -> int:
    """前提確認・計画・適用の順に実行する。"""
    if argv not in ([], ["--dry-run"]):
        print(f"前提確認: failed\n受け付けない引数: {argv}")
        return 1
    step = "前提確認"
    try:
        commits = {scope: str(plugin_entry(scope)["gitCommitSha"]) for scope in SCOPES}
        version = running_version()
        scopes = [scope for scope, commit in commits.items() if not contains_tag(commit)]
        restart = version is None or not contains_tag(revision_of(version))
        print("前提確認: ok")
        step = "計画"
        for scope, commit in commits.items():
            print(f"プラグイン（{scope}）の今の commit: {commit}（{TAG} を{'含まない' if scope in scopes else '含む'}）")
        print(f"{SERVICE} の稼働中のバージョン: {f'応答なし（MainPID {main_pid()}）' if version is None else f'{version}（{TAG} を' + ('含まない）' if restart else '含む）')}")
        if restart and version is not None:
            print(f"切り戻しで起動する commit: {package_commit(version)}")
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
            step = "適用"
            record_before(scopes, restart=restart, version=version)
            apply(scopes, restart=restart)
    except (RuntimeError, OSError, KeyError, ValueError) as error:
        print(f"{step}: failed\n{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
