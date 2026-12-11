"""本物の配信元で外部の資料の確認: 本物の aituber の develop の文書を外部の資料として登録し、表示・お気に入り・コメント・直コミットの反映を確認してから戻す。"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import difflib  # noqa: E402
import inspect  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402
from typing import Any  # noqa: E402

import common  # noqa: E402

# 直コミットのコミットメッセージ
ADD_MESSAGE = "docs: MindStella #837 の外部の資料の確認の行を追加する"
REMOVE_MESSAGE = "docs: MindStella #837 の外部の資料の確認の行を削除する"

# 画面からのコメントの本文
COMMENT_BODY = "MindStella #837 の外部の資料の確認のコメント"


def precheck(argv: list[str]) -> tuple[Any, str] | None:
    """引数・読み込み・対象を確認し、project_index と今の本文を返却する。失敗なら None。"""
    # 引数は無しか --dry-run だけ
    if len(argv) > 1 or (argv and argv[0] != "--dry-run"):
        print("前提確認: failed")
        print(f"引数: {argv}（無しか --dry-run だけを受け付ける）")
        return None
    try:
        project_index = common.import_modules()
        import mcp  # noqa: F401
    except ImportError as error:
        print("前提確認: failed")
        print(f"import: {error}")
        return None
    try:
        row = common.find_row(project_index)
        body = common.read_body(project_index)
    except project_index.ProjectIndexError as error:
        print("前提確認: failed")
        print(f"project-index: {error}")
        return None
    # 文書が無い
    if row is None:
        print("前提確認: failed")
        print(f"{common.SOURCE} の {common.REF} の文書の一覧に {common.DOC_PATH} がありません")
        return None
    # 前回の確認の行が残っている・ワークスペースが残っている: 切り戻しを先に叩く
    if common.MARK_LINE in body or common.WORKSPACE.exists() or common.STATE_DIR.exists():
        print("前提確認: failed")
        print(f"前回の確認の残り（{common.DOC_PATH} の確認の行・{common.WORKSPACE}・{common.STATE_DIR}）があります。切り戻し.py を叩いてください")
        return None
    print("前提確認: ok")
    return project_index, body


def plan(project_index: Any, body: str) -> bool:
    """変わる対象と差分を出し、呼ぶ関数への引数の束縛と直コミットの検査を確認する。"""
    sys.stdout.writelines(
        difflib.unified_diff(
            body.splitlines(keepends=True),
            common.with_mark(body).splitlines(keepends=True),
            fromfile=f"{common.SOURCE}:{common.REF}:{common.DOC_PATH}",
            tofile=f"{common.SOURCE}:{common.REF}:{common.DOC_PATH}",
        )
    )
    print(f"--- /dev/null\n+++ {common.WORKSPACE}（確認の後に削除する）")
    # 呼ぶ関数への引数の束縛
    try:
        inspect.signature(project_index.list_docs).bind(common.pi_port(), common.SOURCE, ref=common.REF)
        inspect.signature(project_index.get_doc).bind(common.pi_port(), common.SOURCE, common.DOC_PATH, ref=common.REF)
        inspect.signature(project_index._call_tool).bind(common.pi_port(), "write_docs", {})
        print("引数の束縛: ok")
    except TypeError as error:
        print("引数の束縛: failed")
        print(str(error))
        return False
    # 確認の行を追加する直コミットが通るか（書き換えない）
    refused = common.write_body(project_index, common.with_mark(body), ADD_MESSAGE, dry_run=True)
    if refused is not None:
        print("直コミットの検査: failed")
        print(refused)
        return False
    print("直コミットの検査: ok")
    return True


class EventReader:
    """配信の書き換えの通知を受け続け、`event: changed` を受けた時刻を記録する。"""

    def __init__(self, url: str) -> None:
        """通知のインターフェースへつなぎ、受け取るスレッドを起動する。"""
        self.changed_at: list[float] = []
        self._response = urllib.request.urlopen(url, timeout=common.HTTP_TIMEOUT_SEC)
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        """行を受け取り、`event: changed` の行の時刻を記録する。閉じたら終える。"""
        try:
            for raw in self._response:
                if raw.decode().strip() == "event: changed":
                    self.changed_at.append(time.monotonic())
        except (OSError, ValueError, AttributeError):
            # 閉じた後の読み取り（close と競合すると AttributeError になる）: 終える
            return

    def close(self) -> None:
        """つながりを閉じる。"""
        self._response.close()


def external_state(url: str, item_id: str) -> dict[str, Any]:
    """記録の取得の外部の資料の状態を返却する。"""
    return (common.http_json(f"{url}api/records").get("external_docs") or {}).get(item_id) or {}


def apply(project_index: Any, body: str) -> dict[str, Any]:
    """確認用のワークスペースで登録・表示・お気に入り・コメント・直コミットの反映を確認し、観測した値を返却する。"""
    observed: dict[str, Any] = {}
    port = common.free_port()
    server = common.start_server(port)
    print("一時の常駐サーバーの起動: changed")
    workspace_id = None
    try:
        # 確認用のワークスペース
        created = common.call_tool(port, "create_workspace", {"folder": str(common.WORKSPACE)})
        workspace_id = created.get("id") or created.get("workspace_id")
        print("確認用のワークスペースの作成: changed")
        # 配信元の行を足した直後は project-index が配信元を再読み込みしており、登録の write_docs が常駐サーバーの打ち切りを超えるため、先に待ち切る
        common.wait_source_reload(project_index, body)
        print("配信元の再読み込みの待ち: ok")
        session = {"cwd": str(common.WORKSPACE)}
        args = {"workspace": str(common.WORKSPACE), "session": session}
        # 外部の資料の登録
        registered = common.call_tool(
            port, "register_external_doc", {**args, "source": common.SOURCE, "ref": common.REF, "path": common.DOC_PATH}
        )
        item_id = str(registered["id"])
        observed["committable"] = registered.get("committable")
        print(f"外部の資料の登録: changed（{item_id}・committable: {observed['committable']}）")
        # 一覧と本文
        url = str(common.call_tool(port, "preview_url", args)["url"]).split("?")[0].rstrip("/") + "/"
        records = common.http_json(f"{url}api/records")
        observed["listed"] = any(item.get("id") == item_id and item.get("external") for item in records.get("docs") or [])
        state = (records.get("external_docs") or {}).get(item_id) or {}
        observed["status"] = state.get("status")
        observed["body_matches"] = state.get("body") == body
        print(f"一覧と本文: {'ok' if observed['listed'] and observed['body_matches'] else 'failed'}")
        # お気に入りとコメント
        favorites = common.http_json(f"{url}api/favorites", body={"id": item_id, "favorite": True})
        observed["favorite"] = item_id in (favorites.get("favorites") or [])
        print(f"お気に入り: {'changed' if observed['favorite'] else 'failed'}")
        common.http_json(f"{url}api/comments", body={"target": item_id, "body": COMMENT_BODY})
        observed["comment"] = True
        print("コメント: changed")
        # MindStella のセッションの代わりに直コミットで修正し、通知と本文の反映を待つ
        events = EventReader(f"{url}api/events")
        try:
            refused = common.write_body(project_index, common.with_mark(body), ADD_MESSAGE, dry_run=False)
            committed_at = time.monotonic()
            observed["committed"] = refused is None
            print(f"確認の行の直コミット: {'changed' if refused is None else 'failed'}")
            if refused is not None:
                print(refused)
                return observed
            deadline = committed_at + common.REFLECT_TIMEOUT_SEC
            while time.monotonic() < deadline:
                reflected = common.MARK_LINE in (external_state(url, item_id).get("body") or "")
                if reflected and any(at >= committed_at for at in events.changed_at):
                    break
                time.sleep(common.POLL_SEC)
            observed["reflected"] = common.MARK_LINE in (external_state(url, item_id).get("body") or "")
            observed["notified"] = any(at >= committed_at for at in events.changed_at)
            observed["reflect_sec"] = round(time.monotonic() - committed_at, 1)
            print(f"画面への反映: {'ok' if observed['reflected'] and observed['notified'] else 'failed'}（{observed['reflect_sec']} 秒）")
        finally:
            events.close()
    finally:
        # 確認の行を削除し、ワークスペースと一時の常駐サーバーを片付ける（登録の解除はワークスペースの削除で済ませる）
        # 1 つが失敗しても残りの片付けを続ける
        try:
            current = common.read_body(project_index)
            if common.MARK_LINE in current:
                refused = common.write_body(project_index, common.without_mark(current), REMOVE_MESSAGE, dry_run=False)
                print(f"確認の行の削除: {'changed' if refused is None else 'failed'}")
                if refused is not None:
                    print(refused)
        except Exception as error:  # noqa: BLE001 - 片付けを続けるため全ての失敗を出して進む
            print("確認の行の削除: failed")
            print(f"{type(error).__name__}: {error}（切り戻し.py で削除する）")
        if workspace_id is not None:
            try:
                # 削除はクローズしたワークスペースだけを受け付ける
                common.call_tool(port, "close_workspace", {"workspace_id": workspace_id})
                common.call_tool(port, "delete_workspace", {"workspace_id": workspace_id})
                print("確認用のワークスペースの削除: changed")
            except Exception as error:  # noqa: BLE001 - 片付けを続けるため全ての失敗を出して進む
                print("確認用のワークスペースの削除: failed")
                print(f"{type(error).__name__}: {error}（切り戻し.py で削除する）")
        common.stop_server(server)
        shutil.rmtree(common.STATE_DIR, ignore_errors=True)
        shutil.rmtree(common.WORKSPACE, ignore_errors=True)
        print("一時の常駐サーバーの停止: changed")
    return observed


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進め、failed があれば 1 を返却する。"""
    checked = precheck(argv)
    if checked is None:
        return 1
    project_index, body = checked
    if not plan(project_index, body):
        return 1
    # dry-run: 計画で止める
    if argv == ["--dry-run"]:
        print("本物の配信元で外部の資料の確認: changed")
        return 0
    observed = apply(project_index, body)
    common.RESULT_FILE.write_text(json.dumps(observed, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = all(
        observed.get(key) is True for key in ("committable", "listed", "body_matches", "favorite", "comment", "committed", "reflected", "notified")
    ) and observed.get("status") == "ok"
    print(f"本物の配信元で外部の資料の確認: {'changed' if passed else 'failed'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
