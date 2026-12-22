"""ゲートウェイのフックへの確認の追加: フックのスクリプトに、外の入口の登録があるかを終了コードで返却する check を追加し、起動スクリプトの登録に確認用のフックを追加する。

常駐サーバーの環境変数には、続けて行う「常駐サーバーの再起動」で入る。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/937/反映作業/ゲートウェイのフックへの確認の追加/実行.py [--dry-run]
"""

from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

# ゲートウェイのフックのスクリプト
HOOK_FILE = Path.home() / ".local" / "bin" / "mindstella-gw-hook"

# 起動スクリプトの登録のファイル
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mindstella"
REGISTRATION_FILE = CONFIG_DIR / "registration.json"
SHELL_FILE = CONFIG_DIR / "shell.sh"

# 登録する確認用のフック
CHECK_ENV = "MINDSTELLA_PREVIEW_CHECK_HOOK"
CHECK_COMMAND = f"{HOOK_FILE} check"

# 書き換える前のファイルのバックアップの場所を記録するファイル（切り戻しが参照する。Git 管理外の状態のフォルダ）
BACKUP_RECORD = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "reflection" / "pr937-ゲートウェイのフックへの確認の追加.json"

# このリポジトリの起動スクリプト（確認用のフックを登録できる）
LAUNCHER = Path("plugins/mindstella/bin/mindstella")

# 登録のコマンドを打ち切る秒数
REGISTER_TIMEOUT_SEC = 60

# フックのスクリプトの書き換え（前の文字列・後の文字列）
REPLACEMENTS = (
    (
        "#   mindstella-gw-hook stop  {ポート} {ワークスペースの名前} {画面のパス}\n",
        "#   mindstella-gw-hook stop  {ポート} {ワークスペースの名前} {画面のパス}\n"
        "#   mindstella-gw-hook check {ポート} {ワークスペースの名前} {画面のパス}\n"
        "#     登録があれば 0、無ければ 3、ゲートウェイに問い合わせられなければ 1 で終わる\n",
    ),
    ("使い方: $0 start|stop {ポート}", "使い方: $0 start|stop|check {ポート}"),
    (
        '\nmkdir -p "$STATE_DIR"\n',
        "\n# 60 秒ごとに呼ばれるため、ログに残さない\n"
        'if [ "$ACTION" = "check" ]; then\n'
        "  # 控えのファイルではなく、ゲートウェイの登録の一覧で判定する\n"
        '  LISTED="$("$GW" ls)" || exit 1\n'
        "  printf '%s\\n' \"$LISTED\" | awk -v path=\"$PAGE_PATH\" "
        "'{ for (i = 1; i <= NF; i++) if ($i == path) found = 1 } END { exit found ? 0 : 3 }'\n"
        "  exit 0\n"
        "fi\n"
        '\nmkdir -p "$STATE_DIR"\n',
    ),
)


def _fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1


def _plan_hook(current: str) -> str | None:
    """check を追加したフックのスクリプトを返却する。既にあれば同じ中身、想定した行が無ければ None。"""
    if '"$ACTION" = "check"' in current:
        return current
    planned = current
    for before, after in REPLACEMENTS:
        if planned.count(before) != 1:
            return None
        planned = planned.replace(before, after)
    return planned


def _syntax_error(text: str) -> str | None:
    """シェルの構文の誤りを返却する。無ければ None。"""
    checked = subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True, check=False)
    return None if checked.returncode == 0 else checked.stderr


def _backup(path: Path, stamp: str) -> Path:
    """同じ場所へバックアップを作り、同じ中身であることを確認してパスを返却する。"""
    copied = path.with_name(f"{path.name}.bak-{stamp}")
    shutil.copy2(path, copied)
    if copied.read_bytes() != path.read_bytes():
        raise OSError(f"バックアップの中身が違います: {copied}")
    return copied


def _replace(path: Path, text: str) -> None:
    """権限を保って、一時ファイルから置き換える。"""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        temporary.write(text)
    shutil.copymode(path, temporary.name)
    os.replace(temporary.name, path)


def main() -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    # 前提確認
    dry_run = sys.argv[1:] == ["--dry-run"]
    if sys.argv[1:] not in ([], ["--dry-run"]):
        return _fail("前提確認", f"受け付けない引数です: {sys.argv[1:]}")
    if not LAUNCHER.is_file() or CHECK_ENV not in Path("plugins/mindstella/skills/mindmap/scripts/register.py").read_text(encoding="utf-8"):
        return _fail("前提確認", f"{LAUNCHER} が確認用のフックを登録できません。変更を含むリポジトリの直下で実行してください")
    try:
        current = HOOK_FILE.read_text(encoding="utf-8")
        registered = json.loads(REGISTRATION_FILE.read_text(encoding="utf-8"))["env"].get(CHECK_ENV)
    except (OSError, ValueError, KeyError) as error:
        return _fail("前提確認", repr(error))
    planned = _plan_hook(current)
    if planned is None:
        return _fail("前提確認", f"{HOOK_FILE} が想定した中身ではありません")
    print("前提確認: ok")
    # 計画（--dry-run もここを通る）
    changes_hook = planned != current
    changes_registration = registered != CHECK_COMMAND
    sys.stdout.writelines(
        difflib.unified_diff(current.splitlines(True), planned.splitlines(True), str(HOOK_FILE), str(HOOK_FILE))
    )
    syntax_error = _syntax_error(planned)
    if syntax_error is not None:
        return _fail("検証", syntax_error)
    print("検証: ok")
    if changes_registration:
        print(f"{CHECK_ENV}: {registered} → {CHECK_COMMAND}")
    if dry_run or not (changes_hook or changes_registration):
        print(f"フックのスクリプトの書き換え: {'changed' if changes_hook else 'skipped'}")
        print(f"起動スクリプトの登録: {'changed' if changes_registration else 'skipped'}")
        return 0
    # 適用（退避 → 置き換え → 登録）
    stamp = time.strftime("%Y%m%d-%H%M%S")
    BACKUP_RECORD.parent.mkdir(parents=True, exist_ok=True)
    # 前の実行の退避があれば、書き換える前のファイルを指すその記録を残す
    if not BACKUP_RECORD.is_file():
        backups = {str(path): str(_backup(path, stamp)) for path in (HOOK_FILE, REGISTRATION_FILE, SHELL_FILE)}
        BACKUP_RECORD.write_text(json.dumps(backups, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"退避: changed（{BACKUP_RECORD}）")
    else:
        print("退避: skipped")
    if changes_hook:
        _replace(HOOK_FILE, planned)
    print(f"フックのスクリプトの書き換え: {'changed' if changes_hook else 'skipped'}")
    if changes_registration:
        command = [str(LAUNCHER), "register", "set", "--env", f"{CHECK_ENV}={CHECK_COMMAND}"]
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=REGISTER_TIMEOUT_SEC)
        if result.returncode != 0:
            return _fail("起動スクリプトの登録", f"{' '.join(command)}: {result.returncode}\n{result.stderr}")
    print(f"起動スクリプトの登録: {'changed' if changes_registration else 'skipped'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
