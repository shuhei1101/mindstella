"""端末が参照するルール索引で、mindstella に変更後の文書が案内されるかを確認する。"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from _common import (  # noqa: E402  `__pycache__` を作らない設定の後に import する
    BRANCH,
    INDEX_NAME,
    KNOWLEDGE,
    StepError,
    failed_cases,
    report,
    run_git,
    run_git_network,
)


def main() -> int:
    """端末と origin の索引の照合の結果を出力し、終了コードを返却する。"""
    try:
        text = (KNOWLEDGE / INDEX_NAME).read_text(encoding="utf-8")
        failures, count = failed_cases(text, switched_index=True)
        if failures:
            raise StepError(step="案内される文書", reason="\n".join(failures))
        print(f"案内される文書: ok（{count} 件の操作）")
        ref = "refs/reflection/rule-index-mindstella-check"
        run_git_network("origin の索引", "fetch", "origin", f"+refs/heads/{BRANCH}:{ref}")
        # ほかの作業による更新を許容するため、端末の索引との一致ではなく、操作の照合で判定する
        origin_text = run_git("origin の索引", "show", f"{ref}:{INDEX_NAME}")
        failures, count = failed_cases(origin_text, switched_index=True)
        if failures:
            raise StepError(step="origin の索引", reason="\n".join(failures))
        print(f"origin の索引: ok（{count} 件の操作）")
    except StepError as error:
        return report(error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
