"""外部の資料の本文と変更を project-index の読み取り API と直コミットで取得できるかを、PoC 用の一時の配信元で確認する。

前提: setup.sh で一時の配信元を作り、端末の設定へ配信元 `poc-external-docs` を登録してある。
mindstella の project_index.py を呼ぶため、`plugins/mindstella/skills/mindmap/scripts` を PYTHONPATH に入れて実行する。
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import project_index as pi

# project-index の待ち受けのポート
PORT = 8786

# PoC 用の一時の配信元
SOURCE = "poc-external-docs"
REPO = Path("/home/shuhei2441/repo/tmp/poc-external-docs/repo")
DOC_PATH = "docs/guide.md"
DOC_ID = "docs/guide.md"

# 直コミットを許可したブランチ（`direct_commit.branches: [poc-*]` に該当し、ワークツリーがある）
TARGET_BRANCH = "poc-external"
# `branches[]` に該当しないブランチ（ワークツリーはある）
NOT_ALLOWED_BRANCH = "other-branch"
# `branches[]` に該当するがワークツリーの無いブランチ
NO_WORKTREE_BRANCH = "poc-noworktree"

# 見回りの間隔（秒）と、直コミットから取得までの上限（間隔 + 5 秒）
POLL_INTERVAL_SEC = 5.0
REFLECT_LIMIT_SEC = POLL_INTERVAL_SEC + 5.0


def get_doc(ref: str, path: str = DOC_PATH) -> tuple[int, dict]:
    """文書の取得（IF-25）を呼び、ステータスと本文を返却する。"""
    query = urllib.parse.urlencode({"ref": ref})
    return pi._request(PORT, "GET", f"/sources/{SOURCE}/docs/{path}?{query}")


def doc_version(ref: str) -> str:
    """文書の一覧（IF-24）から、ブランチの文書のバージョンを返却する。"""
    query = urllib.parse.urlencode({"ref": ref})
    status, body = pi._request(PORT, "GET", f"/sources/{SOURCE}/docs?{query}")
    assert status == 200, body
    return next(d["version"] for d in body["documents"] if d["id"] == DOC_ID)


def branch_head(branch: str) -> str | None:
    """リビジョンの一覧（IF-29）から、ブランチの先頭の commit を返却する。"""
    status, body = pi._request(PORT, "GET", f"/sources/{SOURCE}/refs?commits=0")
    assert status == 200, body
    return next((b["commit"] for b in body["branches"] if b["name"] == branch), None)


def direct_commit(branch: str, version: str, new_body: str) -> tuple[bool, str]:
    """write_docs の直コミットで本文を置き換え、エラーかと結果の文字列を返却する。"""
    result = pi._call_tool(
        PORT,
        "write_docs",
        {
            "source": SOURCE,
            "cwd": str(REPO),
            "operations": [{"op": "update", "id": DOC_ID, "expected_version": version, "set": {"@body": new_body}}],
            "commit": {"message": "docs: PoC の直コミット", "branch": branch},
        },
    )
    return bool(result.is_error), pi._result_text(result)


def main() -> int:
    """成功条件ごとに確認し、結果を JSON で出す。"""
    results: dict[str, dict] = {}

    # 本文の取得: ブランチごとに違う本文が返る
    bodies = {}
    for ref in ("main", TARGET_BRANCH):
        status, body = get_doc(ref)
        bodies[ref] = (status, body.get("body"), body.get("ref"))
    results["本文の取得"] = {
        "ok": bodies["main"][0] == 200
        and bodies[TARGET_BRANCH][0] == 200
        and bodies["main"][1] != bodies[TARGET_BRANCH][1]
        and f"{TARGET_BRANCH} の本文" in (bodies[TARGET_BRANCH][1] or ""),
        "observed": bodies,
    }

    # 存在しない文書・ブランチ: 404 と missing
    s_doc, b_doc = get_doc(TARGET_BRANCH, "docs/none.md")
    s_ref, b_ref = get_doc("no-such-branch")
    results["存在しない文書・ブランチ"] = {
        "ok": s_doc == 404 and b_doc.get("missing") == "doc" and s_ref == 404 and b_ref.get("missing") == "ref",
        "observed": {"doc": [s_doc, b_doc.get("missing")], "ref": [s_ref, b_ref.get("missing")]},
    }

    # 前提が足りないブランチ: branches[] に該当しない・ワークツリーが無い
    _, before = get_doc(NOT_ALLOWED_BRANCH)
    rejected = {}
    for branch in (NOT_ALLOWED_BRANCH, NO_WORKTREE_BRANCH):
        _, cur = get_doc(branch)
        is_error, text = direct_commit(branch, doc_version(branch), "# 書き換え\n")
        _, after = get_doc(branch)
        rejected[branch] = {"is_error": is_error, "text": text[:300], "unchanged": after.get("body") == cur.get("body")}
    results["前提が足りないブランチ"] = {
        "ok": all(v["is_error"] and v["unchanged"] for v in rejected.values()),
        "observed": rejected,
    }

    # 直コミット + 変更の検知 + 反映までの時間: 見回りのスレッドが先頭の commit の変化で本文を再取得する
    head_before = branch_head(TARGET_BRANCH)
    new_body = f"# 確認用のガイド\n\n直コミットした本文 {time.time_ns()}。\n"
    seen: dict[str, float | str | None] = {}
    stop = threading.Event()

    def poll() -> None:
        # 先頭の commit が変わるまで間隔ごとに見回り、変わったら本文を再取得する
        last = head_before
        while not stop.is_set():
            head = branch_head(TARGET_BRANCH)
            if head != last:
                _, doc = get_doc(TARGET_BRANCH)
                seen.update(head=head, body=doc.get("body"), at=time.monotonic())
                return
            stop.wait(POLL_INTERVAL_SEC)

    poller = threading.Thread(target=poll, daemon=True)
    poller.start()
    is_error, text = direct_commit(TARGET_BRANCH, doc_version(TARGET_BRANCH), new_body)
    committed_at = time.monotonic()
    poller.join(timeout=REFLECT_LIMIT_SEC + POLL_INTERVAL_SEC)
    stop.set()
    results["直コミット"] = {"ok": not is_error, "observed": text[:400]}
    elapsed = (seen["at"] - committed_at) if "at" in seen else None
    results["変更の検知"] = {
        "ok": seen.get("head") not in (None, head_before) and seen.get("body") == new_body,
        "observed": {"before": head_before, "after": seen.get("head")},
    }
    results["反映までの時間"] = {
        "ok": elapsed is not None and elapsed <= REFLECT_LIMIT_SEC,
        "observed": {"elapsed_sec": elapsed, "limit_sec": REFLECT_LIMIT_SEC},
    }

    # 複数のワークスペース: 2 つの呼び出し元から同時に取得して同じ本文
    got: list[str | None] = []
    threads = [threading.Thread(target=lambda: got.append(get_doc(TARGET_BRANCH)[1].get("body"))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    results["複数のワークスペース"] = {"ok": len(got) == 2 and got[0] == got[1] == new_body, "observed": got}

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(r["ok"] for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
