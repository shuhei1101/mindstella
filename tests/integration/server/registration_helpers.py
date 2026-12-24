"""外の入口の登録の結合テストの共通の部品（テストの一時フォルダのファイルを登録先に見立てたフックと、ワークスペースの用意）。"""

from __future__ import annotations

import json
import os
import shlex
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .transcriber_helpers import override_sitecustomize

if TYPE_CHECKING:
    from pathlib import Path

    from session_fixtures import SessionWorld

# 起動時のフック・確認用のフック・見回りの間隔を受ける環境変数
START_HOOK_ENV = "MINDSTELLA_PREVIEW_START_HOOK"
CHECK_HOOK_ENV = "MINDSTELLA_PREVIEW_CHECK_HOOK"
WATCH_INTERVAL_ENV = "MINDSTELLA_REGISTRATION_WATCH_INTERVAL"

# 起動時のフック（引数: 設定の JSON・ポート・フォルダの名前・画面のパス）
# 引数を記録してから、決めた回数以降なら失敗し、そうでなければ待ってから画面のパスを登録のファイルへ追記する
START_HOOK_CODE = """
import json
import sys
import time
from pathlib import Path

settings = json.loads(sys.argv[1])
record = Path(settings["started"])
with record.open("a", encoding="utf-8") as stream:
    stream.write(" ".join(sys.argv[2:]) + "\\n")
calls = len(record.read_text(encoding="utf-8").splitlines())
if settings["fail_from"] is not None and calls >= settings["fail_from"]:
    raise SystemExit(settings["fail_code"])
time.sleep(settings["delay_sec"])
deadline = time.monotonic() + settings["release_limit_sec"]
while settings["wait_release"] and not Path(settings["release"]).exists() and time.monotonic() < deadline:
    time.sleep(0.05)
with open(settings["registry"], "a", encoding="utf-8") as stream:
    stream.write(sys.argv[4] + "\\n")
"""

# 確認用のフック（引数: 設定の JSON・ポート・フォルダの名前・画面のパス）
# 確認を記録し、失敗させる合図があれば 1、登録のファイルに画面のパスがあれば 0、無ければ 3 で終わる
CHECK_HOOK_CODE = """
import json
import sys
from pathlib import Path

settings = json.loads(sys.argv[1])
with open(settings["checked"], "a", encoding="utf-8") as stream:
    stream.write(" ".join(sys.argv[2:]) + "\\n")
if Path(settings["check_failing"]).exists():
    raise SystemExit(1)
registry = Path(settings["registry"])
paths = registry.read_text(encoding="utf-8").splitlines() if registry.exists() else []
raise SystemExit(0 if sys.argv[4] in paths else 3)
"""

# 失敗させる起動時のフックの終了コード
FAIL_CODE = 2

# 起動時のフックが合図のファイルを待つ上限の秒数（テストが途中で終わってもフックを残さない）
RELEASE_LIMIT_SEC = 60.0


@dataclass(frozen=True)
class RegistrationHooks:
    """ファイルを外の入口の登録先に見立てた、起動時のフックと確認用のフック。"""

    root: Path

    @property
    def _registry(self) -> Path:
        """登録のファイル（登録した画面のパスが 1 行ずつ）。"""
        return self.root / "hook-registry.txt"

    @property
    def _started(self) -> Path:
        """起動時のフックが受けた引数の記録。"""
        return self.root / "hook-started.txt"

    @property
    def _checked(self) -> Path:
        """確認用のフックが受けた引数の記録。"""
        return self.root / "hook-checked.txt"

    @property
    def check_failing(self) -> Path:
        """ある間は確認用のフックを終了コード 1 で終わらせる合図のファイル。"""
        return self.root / "hook-check-failing"

    @property
    def release(self) -> Path:
        """wait_release の起動時のフックを進ませる合図のファイル。"""
        return self.root / "hook-release"

    def start_hook(
        self, *, delay_sec: float = 0.0, fail_from: int | None = None, wait_release: bool = False
    ) -> str:
        """起動時のフックのコマンドを、環境変数に入れる形式で返却する。fail_from 回目の呼び出しからは登録せずに失敗する。"""
        return _command(
            START_HOOK_CODE,
            {
                "registry": str(self._registry),
                "started": str(self._started),
                "delay_sec": delay_sec,
                "fail_from": fail_from,
                "fail_code": FAIL_CODE,
                "wait_release": wait_release,
                "release": str(self.release),
                "release_limit_sec": RELEASE_LIMIT_SEC,
            },
        )

    def check_hook(self) -> str:
        """確認用のフックのコマンドを、環境変数に入れる形式で返却する。"""
        return _command(
            CHECK_HOOK_CODE,
            {
                "registry": str(self._registry),
                "checked": str(self._checked),
                "check_failing": str(self.check_failing),
            },
        )

    def registered(self) -> list[str]:
        """登録のファイルの画面のパスを登録した順に返却する。"""
        return _lines(self._registry)

    def started(self) -> list[str]:
        """起動時のフックが受けた引数（ポート・フォルダの名前・画面のパス）を、呼ばれた順に返却する。"""
        return _lines(self._started)

    def checked(self) -> list[str]:
        """確認用のフックが受けた引数（ポート・フォルダの名前・画面のパス）を、呼ばれた順に返却する。"""
        return _lines(self._checked)

    def unregister(self, path: str) -> None:
        """登録のファイルから画面のパスの行を削除する（確認用のフックが書きかけを読まないよう置き換える）。"""
        self._replace([line for line in self.registered() if line != path])

    def register(self, path: str) -> None:
        """登録のファイルへ、フックを通さずに画面のパスの行を戻す。"""
        self._replace([*self.registered(), path])

    def _replace(self, paths: list[str]) -> None:
        """登録のファイルを丸ごと置き換える。"""
        temp = self._registry.with_suffix(".tmp")
        temp.write_text("".join(f"{path}\n" for path in paths), encoding="utf-8")
        temp.replace(self._registry)


def _command(code: str, settings: dict[str, object]) -> str:
    """Python のコードに設定の JSON を渡すコマンドを、環境変数に入れる形式で返却する。"""
    return " ".join(shlex.quote(part) for part in (sys.executable, "-c", code, json.dumps(settings)))


def _lines(path: Path) -> list[str]:
    """ファイルの行を返却する。ファイルが無ければ空。"""
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def screen_path(workspace_id: str) -> str:
    """ワークスペースの画面のパス。"""
    return f"/w/{workspace_id}/"


def override_env(root: Path, overrides: dict[str, dict[str, object]]) -> dict[str, str]:
    """常駐サーバーのモジュールの定数を、読み込んだ後に差し替える sitecustomize を通す環境変数を返却する。"""
    hook_dir = root / "constant-overrides"
    hook_dir.mkdir()
    (hook_dir / "sitecustomize.py").write_text(override_sitecustomize(overrides), encoding="utf-8")
    return {"PYTHONPATH": os.pathsep.join(path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path)}


def prepare_workspaces(world: SessionWorld, *names: str) -> list[str]:
    """フックを指定せずに常駐サーバーを 1 度起動してワークスペースを作り、常駐サーバーを止めて ID を返却する。"""
    server = world.start()
    ids = [str(world.create_workspace(name)["id"]) for name in names]
    server.stop()
    world.pi.requests.clear()
    return ids
