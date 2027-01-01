"""常駐サーバーの文脈と、文脈が持つものの契約。

ワークスペースの管理・セッションの管理・起動時の照合・利用枠の見回り・MindStella の API は、
`server.py` を import せずに、ここの契約で文脈を受ける。具象（`server.ServerContext` ほか）は
契約を継承せず、同じ名前と型の属性・メソッドを持って満たす。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from mindstella.features.claude_input.input_records import InputRecord
    from mindstella.features.claude_input.response_state import InputOutcome, ResponseTracker


class RequestLocks(Protocol):
    """ワークスペースごと・フォルダごとの依頼の順番の鍵（workspaces の WorkspaceLocks が満たす）。"""

    def for_workspace(self, workspace_id: str) -> threading.Lock:
        """ワークスペースの ID の鍵を返却する。"""
        ...

    def for_folder(self, folder: Path) -> threading.Lock:
        """フォルダの鍵を返却する。"""
        ...


class TmuxCommandRunner(Protocol):
    """引数の並びで tmux を呼ぶもの（sessions の TmuxRunner とテストの偽が満たす）。"""

    def run(self, args: list[str], stdin: bytes | None = None, *, timeout: float = ...) -> tuple[int, str]:
        """tmux を呼び、終了コードと標準出力を返却する。`timeout` は待つ上限の秒数で、既定は実装が決める。"""
        ...


class ProcessStartReader(Protocol):
    """プロセスの起動時刻を参照するもの（sessions の ProcessInspector とテストの偽が満たす）。"""

    def started_at(self, pid: int) -> str | None:
        """PID の起動時刻を返却する。プロセスが無ければ None。"""
        ...


class PreviewStarter(Protocol):
    """ワークスペースを配り始める配信の台帳（serve の PreviewRegistry が満たす）。"""

    def start(self, root: Path) -> tuple[str, bool]:
        """そのワークスペースを配り始め、画面の URL と今配り始めたかを返却する。"""
        ...


class PreviewUrlSource(Protocol):
    """配っているワークスペースの URL を参照する配信の台帳（serve の PreviewRegistry が満たす）。"""

    def url_of(self, root: Path) -> str | None:
        """そのワークスペースを配っていれば画面の URL を、配っていなければ None を返却する。"""
        ...


class PreviewControl(PreviewStarter, PreviewUrlSource, Protocol):
    """常駐サーバーの文脈が持つ配信の台帳。配り始める・URL を参照するに、配信を止める・外の入口の登録を確認するを加える。"""

    def stop_workspace(self, workspace_id: str) -> None:
        """ワークスペースの ID の配信を止める。"""
        ...

    def url_of_id(self, workspace_id: str) -> str | None:
        """ワークスペースの ID で、配っていれば画面の URL を、配っていなければ None を返却する。"""
        ...

    def ensure_registered(self, workspace_id: str) -> Literal["present", "registered", "unchecked"]:
        """外の入口の登録を確認し、無ければ起動時のフックを呼び直す（ApiError を送出することがある）。"""
        ...

    def wait_start_hook(self, workspace_id: str) -> Literal["present", "registered", "unchecked"]:
        """配り始めたときの起動時のフックの終わりを待つ（ApiError を送出することがある）。"""
        ...


class HomeView(Protocol):
    """ワークスペースの管理・セッションの管理・利用枠の見回りが参照する mindstella のホームの設定（home_settings の HomeSettings が満たす）。"""

    @property
    def balancer_url(self) -> str | None:
        """claude-balancer の常駐の URL。無ければ None。"""
        ...

    @property
    def release_on_limit(self) -> bool:
        """利用上限で止まったときにアカウントを返却するか。"""
        ...

    @property
    def repository_path(self) -> str | None:
        """mindstella のリポジトリの作業ツリーのパス（`~` を展開しない）。無ければ None。"""
        ...

    def query_url(self) -> str:
        """claude-balancer へ問い合わせる URL を返却する。"""
        ...


class MigrationGateControl(Protocol):
    """起動時の照合・ワークスペースの管理・MindStella の API が呼ぶ移し替え待ちの操作（migration_gate の MigrationGate が満たす）。"""

    def arm(self, workspace_ids: Iterable[str]) -> None:
        """渡した ID を全て移し替え待ちにする。"""
        ...

    def set_folder(self, workspace_id: str, folder: Path) -> None:
        """ID のフォルダを記録する。"""
        ...

    def finish(self, workspace_id: str) -> None:
        """ID を移し替え待ちから除く。"""
        ...

    def fail(self, workspace_id: str, message: str) -> None:
        """ID を移し替え待ちから除いて失敗を記録する。"""
        ...

    def release_all(self) -> None:
        """全ての移し替え待ちを解く。"""
        ...

    def is_ready(self, workspace_id: str) -> bool:
        """待たずに、ID が移し替え待ちでも移し替えの失敗でもないかを返却する。"""
        ...

    def wait(self, workspace_id: str, folder: Path | None = None) -> None:
        """ID が移し替え待ちなら終わるまで待ち、失敗していればエラーを送出する。"""
        ...


class PaneLocks(Protocol):
    """MCP の再接続・セッションの管理・見回りが使用する、ペインごとの鍵と、入力のやり直し（claude_input の InputTargets が満たす）。"""

    @property
    def responses(self) -> ResponseTracker:
        """応答の途中の判定。"""
        ...

    def pane_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの入力を重ねないための鍵を返却する。"""
        ...

    def reconnect_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの MCP の再接続を同時に 1 件にするための鍵を返却する。"""
        ...

    def retry(self, root: Path, expected: InputRecord) -> InputOutcome:
        """取り込んでいない送信の通知を入力し直す。"""
        ...

    def enter_resume_message(
        self,
        root: Path,
        text: str,
        *,
        can_enter: Callable[[], bool],
        is_delivered: Callable[[], bool],
        confirms_only: bool = False,
    ) -> InputOutcome:
        """空の入力欄に再開の文を入力するか、残っている再開の文を確定する。"""
        ...

    def confirm_first_message(self, root: Path) -> InputOutcome:
        """入力欄に残っている起動メッセージを、貼らずに確定する。"""
        ...

    def resolve_prompt_id(self, root: Path) -> None:
        """通知を処理した応答の ID を入力の状況に記録する。"""
        ...


class ResidentContext(Protocol):
    """`ctx` で受ける常駐サーバーの文脈（server の ServerContext が満たす）。"""

    @property
    def port(self) -> int:
        """待ち受けのポート。"""
        ...

    @property
    def pi_port(self) -> int:
        """project-index のポート。"""
        ...

    @property
    def state_root(self) -> Path:
        """状態のフォルダ。"""
        ...

    @property
    def settings_file(self) -> Path:
        """グローバルの設定のファイル。"""
        ...

    @property
    def locks(self) -> RequestLocks:
        """依頼の順番の鍵。"""
        ...

    @property
    def previews(self) -> PreviewControl:
        """プレビューの配信。"""
        ...

    @property
    def tmux(self) -> TmuxCommandRunner:
        """tmux のコマンドを呼ぶもの。"""
        ...

    @property
    def proc(self) -> ProcessStartReader:
        """プロセスの起動時刻を参照するもの。"""
        ...

    @property
    def write_lock(self) -> threading.Lock:
        """プロセスの中の書き換えの鍵。"""
        ...

    @property
    def home(self) -> HomeView:
        """mindstella のホームの設定。"""
        ...

    @property
    def migration_gate(self) -> MigrationGateControl:
        """移し替え待ち。"""
        ...

    @property
    def input_targets(self) -> PaneLocks:
        """ペインへの入力の鍵。"""
        ...
