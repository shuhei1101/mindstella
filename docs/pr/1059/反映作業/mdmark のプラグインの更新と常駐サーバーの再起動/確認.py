"""mdmark のプラグインと常駐サーバーが、TAG 以降のコードで動いているかを確認する。対象の状態は変えない。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PLUGIN, SCOPES, SERVICE, SERVICE_URL, TAG, contains_tag, main_pid, plugin_entry, revision_of, running_version  # noqa: E402


def server_revision() -> tuple[str, str]:
    """稼働中の常駐サーバーのバージョンと、ビルドの元の commit かタグを返却する。"""
    version = running_version()
    if version is None:
        raise RuntimeError(f"{SERVICE_URL} の initialize に応答がありません（MainPID {main_pid()}）")
    return version, revision_of(version)


def plugin_revision(scope: str) -> tuple[str, str]:
    """指定した範囲のプラグインの commit を、表示と判定の値として返却する。"""
    commit = str(plugin_entry(scope)["gitCommitSha"])
    return commit, commit


def main() -> int:
    """対象ごとに commit を取り、TAG の commit を含むかを出力する。"""
    targets = [(f"プラグイン {PLUGIN}（{scope}）", lambda scope=scope: plugin_revision(scope)) for scope in SCOPES]
    targets.append((f"常駐サーバー {SERVICE}", server_revision))
    failed = False
    for label, read in targets:
        try:
            shown, revision = read()
            result = "ok" if contains_tag(revision) else "failed"
            detail = f"{shown} は {TAG} を{'含む' if result == 'ok' else '含まない'}"
        except (RuntimeError, OSError, KeyError, ValueError) as error:
            result, detail = "failed", str(error)
        print(f"{label}: {result}\n{detail}")
        failed = failed or result == "failed"
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
