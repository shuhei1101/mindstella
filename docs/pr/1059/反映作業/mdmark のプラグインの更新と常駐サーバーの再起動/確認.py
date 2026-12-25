"""mdmark のプラグインと常駐サーバーが、TAG 以降のコードで動いているかを確認する。対象の状態は変えない。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PLUGIN, SCOPES, SERVICE, TAG, contains_tag, listening, plugin_entry, server_commit  # noqa: E402


def main() -> int:
    """対象ごとに commit を取り、TAG の commit を含むかを出力する。"""
    targets = [(f"プラグイン {PLUGIN}（{scope}）", lambda scope=scope: str(plugin_entry(scope)["gitCommitSha"])) for scope in SCOPES]
    targets.append((f"常駐サーバー {SERVICE}", server_commit))
    failed = False
    for label, read_commit in targets:
        try:
            commit = read_commit()
            result = "ok" if contains_tag(commit) else "failed"
            detail = f"{commit} は {TAG} を{'含む' if result == 'ok' else '含まない'}"
        except (RuntimeError, OSError, KeyError, ValueError) as error:
            result, detail = "failed", str(error)
        print(f"{label}: {result}\n{detail}")
        failed = failed or result == "failed"
    ready = listening()
    print(f"常駐サーバーの待ち受け: {'ok' if ready else 'failed'}")
    return 1 if failed or not ready else 0


if __name__ == "__main__":
    sys.exit(main())
