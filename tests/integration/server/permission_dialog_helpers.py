"""許可の確認画面への対応の結合テストの補助（確認画面の見本と、救助エージェントとして起動された偽の Claude Code の Mock）。"""

from __future__ import annotations

import json
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from dialog_samples import bash_rows, call_row, dialog_rows, result_row, user_row
from json_values import as_dict, as_int, as_str

from .pane_claude_helpers import DialogCall, DialogView

if TYPE_CHECKING:
    from collections.abc import Sequence

# 描画の幅（ペインの 80 文字に収める）
ROW_WIDTH = 76

# 選択肢の行
OPTION_ROW = re.compile(r"^ [❯ ] \d+\. ")

# サブエージェントの会話の記録
SUBAGENT_FILE = "subagents/agent-a1.jsonl"

# 救助エージェントとして起動された偽の Claude Code が、判断の理由に入れる文
JUDGE_REASON = "作業の中で作成したファイルのみが対象のため"


@dataclass(frozen=True, kw_only=True)
class JudgeCall:
    """救助エージェントの 1 回の起動。"""

    pid: int
    # 起動した時刻（巻き戻らない時計の秒）
    at: float
    args: list[str]
    # 標準入力で受けた材料
    request: str


@dataclass(frozen=True)
class JudgeMock:
    """救助エージェントとして起動された偽の Claude Code の結果を決め、受けた材料を参照する。"""

    record_dir: Path

    def answer(
        self,
        verdict: str = "safe",
        *,
        targets: Sequence[str | Path] = (),
        reason: str = JUDGE_REASON,
        resolved: bool = True,
        allowed: Sequence[dict[str, object]] | None = None,
        held: bool = False,
    ) -> None:
        """次の起動から返却する判断を決める。allowed は、許可の一覧を指定された場合のみ指定する。held が真なら、release まで返却しない。"""
        output: dict[str, object] = {
            "verdict": verdict,
            "reason": reason,
            "targets": [str(target) for target in targets],
            "all_targets_resolved": resolved,
        }
        if allowed is not None:
            output["allowed"] = list(allowed)
        self.reply(judge_stdout(output), held=held)

    def reply(self, stdout: str, *, exit_code: int = 0, held: bool = False) -> None:
        """次の起動からの標準出力と終了コードを決める。held が真なら、release まで終わらない。"""
        plan = {"stdout": stdout, "exit_code": exit_code, "held": held}
        (self.record_dir / "judge-plan.json").write_text(json.dumps(plan), encoding="utf-8")

    def release(self) -> None:
        """待たせている救助エージェントを終える。"""
        (self.record_dir / "judge-release").touch()

    def calls(self) -> list[JudgeCall]:
        """救助エージェントの起動を、起動した順に返却する。"""
        path = self.record_dir / "judges.jsonl"
        if not path.exists():
            return []
        # 書き込みかけの最後の行は参照しない
        lines = path.read_text(encoding="utf-8").split("\n")[:-1]
        entries = [as_dict(cast("object", json.loads(line))) for line in lines]
        return [
            JudgeCall(
                pid=as_int(entry["pid"]),
                at=cast("float", entry["at"]),
                args=cast("list[str]", entry["args"]),
                request=as_str(entry["request"]),
            )
            for entry in entries
        ]


def judge_stdout(output: dict[str, object] | None) -> str:
    """`claude -p --output-format stream-json` の出力を作る。"""
    events: list[dict[str, object]] = [
        {"type": "system", "subtype": "init", "model": "claude-test"},
        {"type": "result", "subtype": "success", "structured_output": output},
    ]
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


def is_ended(pid: int) -> bool:
    """プロセスが終わっているか（回収を待つプロセスを含む）を返却する。"""
    try:
        status = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except (FileNotFoundError, ProcessLookupError):
        return True
    # コマンドの名前の括弧の後ろが、プロセスの状態
    return status.rpartition(")")[2].split()[0] == "Z"


def dialog_view(
    rows: Sequence[str],
    name: str,
    given: dict[str, object],
    folder: Path,
    *,
    ids: Sequence[str] = ("t1",),
    file: str = "",
    closes: bool = True,
) -> DialogView:
    """確認画面と、その画面が回答を待つ呼び出しを作る。ids の数だけ、同じ入力の呼び出しを書き込む。"""
    calls = [
        DialogCall(
            rows=(user_row(), call_row(call_id, name, given, cwd=folder)),
            results=(result_row(call_id),),
            file=file,
        )
        for call_id in ids
    ]
    return DialogView(rows=_wrapped(rows), calls=tuple(calls), closes=closes)


def bash_dialog(
    command: str,
    folder: Path,
    *,
    reason: Sequence[str] = (),
    ids: Sequence[str] = ("t1",),
    file: str = "",
    closes: bool = True,
) -> DialogView:
    """コマンドの実行の確認画面を作る。"""
    rows = bash_rows(command, reason=reason)
    return dialog_view(rows, "Bash", {"command": command}, folder, ids=ids, file=file, closes=closes)


def edit_dialog(name: str, folder: Path) -> DialogView:
    """作業フォルダの下のファイル name の編集の確認画面を作る。"""
    rows = dialog_rows(
        (" Edit file", f" {name}"),
        (" 1 -alpha", " 1 +beta"),
        question=f"Do you want to make this edit to {name}?",
    )
    given: dict[str, object] = {
        "file_path": str(folder / name),
        "old_string": "alpha",
        "new_string": "beta",
    }
    return dialog_view(rows, "Edit", given, folder)


def allowed_part(number: int, folder: str | Path, *targets: str | Path) -> dict[str, object]:
    """許可の一覧の項目に該当した部分を作る。"""
    return {"id": f"AO-{number:08x}", "targets": [str(target) for target in targets], "folder": str(folder)}


def outside_edit_dialog(path: Path, folder: Path) -> DialogView:
    """作業フォルダの外のファイルの編集の確認画面を作る。"""
    rows = dialog_rows(
        (" Edit file", f" {path}"),
        (" 1 -alpha", " 1 +beta"),
        question=f"Do you want to make this edit to {path.name}?",
    )
    given: dict[str, object] = {"file_path": str(path), "old_string": "alpha", "new_string": "beta"}
    return dialog_view(rows, "Edit", given, folder)


def _wrapped(rows: Sequence[str]) -> tuple[str, ...]:
    """幅を超える行を、本物の画面と同じく、字下げした行に折り返す（選択肢の続きは、選択肢の文の位置にそろえる）。"""
    found: list[str] = []
    for row in rows:
        indent = " " * 6 if OPTION_ROW.match(row) else " "
        found += textwrap.wrap(row, ROW_WIDTH, subsequent_indent=indent) or [row]
    return tuple(found)
