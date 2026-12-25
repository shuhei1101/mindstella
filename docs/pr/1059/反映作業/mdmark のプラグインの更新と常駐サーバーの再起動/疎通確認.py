"""対象のコマンド・クローン・常駐サーバーへ、読み取りのみでつながるかを確認する。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import MDMARK_CLONE, SCOPES, SERVICE, TAG, listening, plugin_entry, run, server_commit  # noqa: E402


def main() -> int:
    """対象ごとに結果の行を出力する。"""
    checks = {
        "Claude Code": lambda: run("claude", "--version"),
        "mdmark のリモート": lambda: run("git", "-C", str(MDMARK_CLONE), "ls-remote", "origin", "refs/heads/develop"),
        f"{TAG} のタグ": lambda: run("git", "-C", str(MDMARK_CLONE), "rev-parse", f"{TAG}^{{commit}}"),
        "プラグインの記録": lambda: "・".join(f"{scope}={plugin_entry(scope)['gitCommitSha']}" for scope in SCOPES),
        SERVICE: server_commit,
    }
    failed = False
    for label, check in checks.items():
        try:
            print(f"{label}: ok（{check()}）")
        except (RuntimeError, OSError, KeyError, ValueError) as error:
            print(f"{label}: failed\n{error}")
            failed = True
    ready = listening()
    print(f"常駐サーバーの待ち受け: {'ok' if ready else 'failed'}")
    return 1 if failed or not ready else 0


if __name__ == "__main__":
    sys.exit(main())
