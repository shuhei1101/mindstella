"""ツールのエラーにする例外。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# 外部の資料で見つからないもの → メッセージの呼び名
_EXTERNAL_MISSING_LABELS = {"source": "配信元", "ref": "ブランチ", "doc": "文書"}

# 手番を返却できない理由ごとのメッセージ
_OPEN_TASKS_MESSAGE = "未着手・進行中のタスクが残っています（保留・完了・中止にしてから呼び直してください）"
_UNDECIDED_THREADS_MESSAGE = (
    "利用者が既読で返信のないスレッドが残っています"
    "（set_thread_status でクローズにするか、keep と理由で残してから呼び直してください）"
)
_PENDING_FEEDBACK_MESSAGE = (
    "指摘の登録の指定が無いスレッドが残っています"
    "（reply・set_thread_status・update_thread の feedback で、登録先のタスクか、登録する指摘が無いことを"
    "指定してから呼び直してください）"
)

# 本文に記載の警告がある `commit` を拒否するメッセージ
BODY_WARNINGS_MESSAGE = (
    "本文に記載の警告があります（修正してから呼び直してください。"
    "本文が正しく、点検の誤りと確認できた場合のみ、force を true にして呼び直してください）"
)

# 保存で書き込めない編集の理由
type _BlockedReason = Literal["changed", "missing", "referenced", "unwritable", "invalid"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockedEdit:
    """保存の 409 の `blocked[]` の 1 件。"""

    id: str
    reason: _BlockedReason
    # 利用者に出す日本語の理由
    detail: str
    # `referenced` のとき、削除する項目を指している項目の ID
    refs: list[str] = field(default_factory=list)


class MindmapError(Exception):
    """起点（`call_tool`）が捕まえてツールのエラーにする例外の親。配信は子の種類でステータスコードを決める。"""

    def __init__(self, message: str, lines: list[str] | None = None) -> None:
        """メッセージと、`エラー: {内容}` の後に続けて本文に出す行を持つ。"""
        super().__init__(message)
        self.lines: list[str] = lines if lines is not None else []


class WorkspaceNotFoundError(MindmapError):
    """`.mindstella/config.yaml` が無いフォルダを指した。直下に前のバージョンの設定ファイルだけがあるフォルダでは、`lines` に移し替えの案内を持つ。"""


class WorkspaceExistsError(MindmapError):
    """`.mindstella/config.yaml` か、直下の `config.yaml`・`mindmap.yaml`（前のバージョンの設定ファイル）が既にあるフォルダに作ろうとした。直下の前のバージョンの設定ファイルでは、`lines` に移し替えの案内を持つ。"""


class RootFolderExistsError(MindmapError):
    """記録の無いフォルダの直下に、本文か埋め込むファイルのフォルダと同じ名前のフォルダ（`docs/`・`files/`）が既にある。"""


class SchemaMismatchError(MindmapError):
    """書き込もうとした・書き出そうとした・読み込もうとしたワークスペースがスキーマに合わない。"""

    def __init__(self, lines: list[str], *, legacy: bool = False) -> None:
        """合わない箇所ごとの `{ファイル名}: {キーのパス}: {理由}` の行と、前のバージョンの形式の問題があるかを持つ。"""
        super().__init__("スキーマに合いません", lines)
        # 問題に前のバージョンの形式（資料の `done`・題名の無い設定・`field` を持つ設定）のものがあるか
        self.legacy = legacy


class ItemNotFoundError(MindmapError):
    """引き渡した ID の項目が無い。"""


class SettingsInvalidError(MindmapError):
    """既定の書き換えの要求の本文に `visible_kinds` が無い・値が合わない、またはほかのキーがある。メッセージは `{キー}: {理由}`。"""


class OptionNotFoundError(MindmapError):
    """検討事項が引き渡した記号の案を持たない（`adopt` の切り替え・`edit_option` の `update`・`remove`）。"""


class OptionExistsError(MindmapError):
    """`edit_option` の `add` で、検討事項が同じ記号の案を既に持つ。"""


class AdoptedOptionError(MindmapError):
    """`edit_option` の `remove` で、採用している案を指した。"""


class LastOptionError(MindmapError):
    """`edit_option` の `remove` で、案を必須にする状態の検討事項の最後の案を指した。"""


class PresetNameTakenError(MindmapError):
    """名前が既にあるプリセットと NFKC と大文字小文字をそろえて重なる。"""

    def __init__(self, taken: str) -> None:
        """重なった既にある名前を持つ。"""
        super().__init__(f"プリセットの名前が重なります: {taken}")


class PresetNotFoundError(MindmapError):
    """名前に該当するプリセットが無い。"""

    def __init__(self, name: str, names: list[str]) -> None:
        """指定した名前と、今あるプリセットの名前の並びを持つ。"""
        listed = "・".join(names) if names else "なし"
        super().__init__(f"プリセットがありません: {name}（あるプリセット: {listed}）")


class ItemReferencedError(MindmapError):
    """削除しようとした項目をほかの記録が指している。`lines` に指している記録ごとの `{ファイル名}: {指している側の ID かキーのパス}: {キー}` の行を持つ。"""


class WriteFailedError(MindmapError):
    """ファイルの書き込み・置き換えで OSError が起きた。"""


class ConcurrentWriteError(MindmapError):
    """置き換える直前に、書き換える種類の YAML が読み込んだときと違う（ほかのセッションが間に書き込んだ）。"""

    def __init__(self, file_name: str) -> None:
        """書き換えられたファイル名を持ち、メッセージを `記録がほかから書き換えられました: {ファイル名}` にする。"""
        super().__init__(f"記録がほかから書き換えられました: {file_name}")
        self.file_name = file_name


class GitLockedError(MindmapError):
    """先の書き込みを記録する前に、ほかの Git の操作のインデックスのロックを見つけた。書き換えの鍵を解除して待つ合図にする。"""

    def __init__(self, lock: str) -> None:
        """ロックの場所を持ち、メッセージを `Git の操作の途中です: {ロックの場所}` にする。"""
        super().__init__(f"Git の操作の途中です: {lock}")
        self.lock = lock


class NotMindStellaSessionError(MindmapError):
    """MindStella のセッションに限るツールを、そのワークスペースの MindStella のセッションでない呼び出しが呼んだ。"""

    def __init__(self, tool: str) -> None:
        """呼んだツールの名前を持ち、メッセージを `MindStella のセッションだけが呼べます: {ツール}` にする。"""
        super().__init__(f"MindStella のセッションだけが呼べます: {tool}")
        self.tool = tool


class ArgumentError(MindmapError):
    """ツールが確認する引数の誤り（一緒に使用しない引数・値の構造が違う・`out` が `.html` で終わらない）。"""

    def __init__(self, argument: str, reason: str) -> None:
        """誤った引数の名前と理由を持ち、メッセージを `引数の誤り: {引数の名前}: {理由}` にする。"""
        super().__init__(f"引数の誤り: {argument}: {reason}")
        self.argument = argument


class InvalidAllowedOperationError(ArgumentError):
    """許可の一覧へ追加する項目の引数が、文字数・書式・指定できる場所の決まりに反している。"""

    def __init__(self, argument: str, value: str, reason: str) -> None:
        """誤った引数の名前・値・理由を持つ。"""
        super().__init__(argument, f"{value}（{reason}）")


class AllowlistInvalidError(MindmapError):
    """許可の一覧の書式が誤っているため、一覧を使用できない。"""

    def __init__(self, path: Path, detail: str) -> None:
        """一覧のファイルの絶対パスと、誤っている箇所を持つ。"""
        super().__init__(f"許可の一覧の書式が誤っています: {path}: {detail}")


class AllowedOperationNotFoundError(MindmapError):
    """指定した ID の項目が、許可の一覧に無い。"""

    def __init__(self, operation_id: str) -> None:
        """指定した ID を持つ。"""
        super().__init__(
            f"許可の一覧に項目がありません: {operation_id}（allowed_operations で今の一覧を確認してください）"
        )


class HandBackRejectedError(MindmapError):
    """手番を返却する `commit` で、未着手・進行中のタスクか、扱いを決めていないスレッドか、指摘の登録の指定が無いスレッドが残っている。"""

    def __init__(
        self,
        task_lines: Sequence[str] = (),
        thread_lines: Sequence[str] = (),
        warning_lines: Sequence[str] = (),
        *,
        feedback_lines: Sequence[str] = (),
    ) -> None:
        """残っている種類ごとに、メッセージと行を並べる。最初の種類のメッセージを例外のメッセージにし、本文の記載の警告の行は最後に続ける。"""
        sections = [
            (message, lines)
            for message, lines in (
                (_OPEN_TASKS_MESSAGE, task_lines),
                (_UNDECIDED_THREADS_MESSAGE, thread_lines),
                (_PENDING_FEEDBACK_MESSAGE, feedback_lines),
                (BODY_WARNINGS_MESSAGE, warning_lines),
            )
            if lines
        ]
        (first, first_lines), *rest = sections
        super().__init__(
            first, [*first_lines, *(line for message, lines in rest for line in (f"エラー: {message}", *lines))]
        )


class BodyWarningsError(MindmapError):
    """`commit` の点検待ちの本文に記載の警告があり、強制でない。"""

    def __init__(self, warning_lines: list[str]) -> None:
        """警告の行を持つ。"""
        super().__init__(BODY_WARNINGS_MESSAGE, warning_lines)


class DownloadFailedError(MindmapError):
    """配る書き出しで jsDelivr から配布ファイルかライセンスの本文を取れないか、配布ファイルが `integrity` と合わない。"""


class EmbeddedFileMissingError(MindmapError):
    """配る書き出しで、資料の本文（Markdown）が `../files/{名前}` で指すファイルが無いか、ファイルのフォルダの外部を指す。メッセージに読み込めないファイルごとの資料の ID と本文のパス。"""


class WorkspaceNewerError(MindmapError):
    """ワークスペースのバージョンがプラグインのバージョンより新しいのに、手順を適用する・バージョンを書き込もうとした。メッセージに 2 つのバージョンとプラグインの更新の案内を持つ。"""


class StepFailedError(MindmapError):
    """移し替えの手順が失敗し、コピーから戻した。メッセージは `{バージョン} の手順 {番号}（{操作}）: {理由}`。"""


class StepsInvalidError(MindmapError):
    """プラグインの `steps.yaml` が読み込めないか、手順の構造のスキーマに合わない。`lines` は合わない箇所。"""


class ThreadNotFoundError(MindmapError):
    """引き渡した ID のスレッドが無い。"""


class ThreadClosedError(MindmapError):
    """クローズのスレッドへ返信しようとした。メッセージにオープンに戻す手段を持つ。"""


class RuleUnreadableError(MindmapError):
    """ワークスペースの直下のルールのファイル（CLAUDE.local.md・CLAUDE.md）がファイルでない・読めない・UTF-8 として解釈できない。配信は 500 にする。"""


class FeedbackTaskNotFoundError(MindmapError):
    """指摘の登録の指定に、`tasks.yaml` に無い ID がある。"""

    def __init__(self, task_ids: Sequence[str]) -> None:
        """無い ID を全て持つ。"""
        super().__init__(f"指摘の登録先のタスクがありません: {'、'.join(task_ids)}")


class FeedbackTargetMissingError(MindmapError):
    """指摘の登録を指定したスレッドに、取り込み済みの利用者の書き込みが無い。"""

    def __init__(self, thread_id: str) -> None:
        """スレッドの ID と、取り込む手段を持つ。"""
        super().__init__(
            f"スレッド {thread_id} に取り込み済みの利用者の書き込みがありません。"
            "thread で読み込み、take を true にして取り込んでください"
        )


class ThreadCloseRejectedError(MindmapError):
    """取り込み待ちの利用者の書き込みか利用者が未読の AI の書き込みのあるスレッドを、AI がクローズにしようとした。`lines` に該当した条件ごとの書き込みの ID と案内を持つ。"""


class ThreadKeepRejectedError(MindmapError):
    """クローズのスレッドか、AI が取り込んでいない利用者の書き込みのあるスレッドを残そうとした。`lines` に取り込み待ちの案内の行を持つ。配信は 409 にする。"""


class WorkspaceIdConflictError(MindmapError):
    """配ろうとしたワークスペースの ID が、配っている別のフォルダの ID と同じ（フォルダをコピーした・別の場所へクローンした）。"""


class CommentInvalidError(MindmapError):
    """コメント・下書き・まとめて送信するの要求のキーが無い・型が違う、本文が空白だけか上限を超える、箇所の構造が崩れている。メッセージは `{キーのパス}: {理由}`。"""


class CommentNotFoundError(MindmapError):
    """引き渡した ID のコメントがレビュー中に無い。メッセージに無い ID（複数なら `、` でつなぐ）。"""


class CommentConflictError(MindmapError):
    """箇所が今の項目に合わない・向けた項目が消えた・元に戻す ID が使用できない。`stale` に合わないコメントの `(ID, 理由)` を溜めた順に持つ（まとめて送信するときだけ）。"""

    def __init__(self, message: str, *, stale: list[tuple[str, str]] | None = None) -> None:
        """合わない理由と、合わないコメントごとの ID と理由を持つ。"""
        super().__init__(message)
        self.stale: list[tuple[str, str]] = stale if stale is not None else []


class EditInvalidError(MindmapError):
    """保存待ちの編集の追加の本文の構造・キー・値の型が合わない、または保存待ちが空のまま保存した。メッセージは合わないキーと理由。"""


class EditNotFoundError(MindmapError):
    """取り消す編集、または編集する項目・仮の ID・案が無い。メッセージは無い ID か記号。"""


class EditConflictError(MindmapError):
    """追加する案の記号が既にある、または削除を溜めた項目へ削除以外の編集を溜めようとした。メッセージは理由。"""


class EditsBlockedError(MindmapError):
    """まとめて保存で、書き込めない編集が 1 件以上ある。`blocked` に書き込めない編集を溜めた順に持つ。"""

    def __init__(self, message: str, *, blocked: list[BlockedEdit]) -> None:
        """メッセージと、書き込めない編集の並びを持つ。"""
        super().__init__(message)
        self.blocked: list[BlockedEdit] = blocked


class ExternalDocNotFoundError(MindmapError):
    """外部の資料の登録で、配信元・ブランチ・文書のどれかが無い。配信は 404 にする。"""

    def __init__(self, missing: Literal["source", "ref", "doc"], value: str) -> None:
        """無いものと値を持ち、メッセージを `{配信元・ブランチ・文書}がありません: {値}` にする。"""
        super().__init__(f"{_EXTERNAL_MISSING_LABELS[missing]}がありません: {value}")
        self.missing = missing


class ExternalDocWithoutBodyError(MindmapError):
    """登録しようとした外部の文書が本文も変換の結果も持たない。配信は 400 にする。"""

    def __init__(self, path: str, conversion_error: str | None = None) -> None:
        """メッセージを `本文を持たない文書です: {パス}` にし、変換が失敗した理由があれば改行して続ける。"""
        message = f"本文を持たない文書です: {path}"
        # 配信元の変換が失敗した: 理由を続ける
        if conversion_error is not None:
            message += f"\n変換に失敗しました: {conversion_error}"
        super().__init__(message)
        self.path = path
        self.conversion_error = conversion_error


class ProjectIndexUnavailableError(MindmapError):
    """外部の資料の登録で project-index につながらない・想定しないステータスを返却した。配信は 502 にする。"""

    def __init__(self, reason: str) -> None:
        """メッセージを `project-index につながりません: {理由}` にする。"""
        super().__init__(f"project-index につながりません: {reason}")


class NotExternalDocError(MindmapError):
    """登録の解除で指定した資料が `external` を持たない。配信は 400 にする。"""

    def __init__(self, item_id: str) -> None:
        """メッセージを `外部の資料ではありません: {ID}` にし、本文の資料の削除の手段を添える。"""
        super().__init__(
            f"外部の資料ではありません: {item_id}",
            ["本文の資料は project-index の delete_docs で削除してください"],
        )


class ApiError(MindmapError):
    """MindStella の API とそのツールが返却するエラー。`api.problem_response` が problem+json に、起点がツールのエラーにする。"""

    def __init__(self, status: int, stage: str, detail: str, **extra: object) -> None:
        """ステータス・失敗した段階・日本語の理由と、応答に追加する拡張のメンバーを持つ。"""
        super().__init__(detail)
        self.status = status
        self.stage = stage
        self.detail = detail
        self.extra: dict[str, object] = extra
