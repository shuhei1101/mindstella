"""記録の項目・設定・スレッド・保存待ちの編集を、スキーマと同じキーの TypedDict で表す型。

ファイルの入出力を持たず、型だけを持つ。
キーと必須のキーはスキーマ（schemas/*.schema.json）の properties と required に一致させる。
"""

from typing import Literal, NotRequired, TypedDict

# --- 項目の共通部分（common.schema.json） ---


class Tag(TypedDict):
    """項目の tags[] の 1 件。"""

    name: str
    main: NotRequired[bool]


class Related(TypedDict):
    """項目の related[] の 1 件。"""

    to: str
    type: Literal["depends_on", "parent", "for", "see_also"]


class Link(TypedDict):
    """項目と設定の links[] の 1 件。"""

    title: str
    url: str


class ItemBase(TypedDict):
    """7 種類の項目が共通に持つキー。"""

    id: str
    title: str
    tags: NotRequired[list[Tag]]
    related: NotRequired[list[Related]]
    links: NotRequired[list[Link]]


# --- 種類ごとの項目 ---


class DecisionOption(TypedDict):
    """検討事項の options[] の 1 件。"""

    key: str
    content: str
    pros: NotRequired[str | list[str]]
    cons: NotRequired[str | list[str]]
    note: NotRequired[str]
    adopted: NotRequired[bool]
    recommended: NotRequired[bool]
    reason: NotRequired[str]


class UserChoice(TypedDict):
    """検討事項の user_choice（利用者が選んだ案）。"""

    key: str
    at: str


# 検討事項の状態（kinds.json の decisions の statuses と同じ並び）
type DecisionStatus = Literal["要見直し", "未決定", "保留", "未整理", "決定済み", "対象外", "取り下げ"]


class DecisionItem(ItemBase):
    """decisions.yaml の項目。"""

    status: DecisionStatus
    lead: NotRequired[str]
    answer: NotRequired[str]
    options: NotRequired[list[DecisionOption]]
    reason: NotRequired[str]
    body: NotRequired[str]
    sources: NotRequired[list[str]]
    user_choice: NotRequired[UserChoice]


class TaskItem(ItemBase):
    """tasks.yaml の項目。"""

    task_type: Literal["作業", "調査", "検証"]
    status: Literal["未着手", "進行中", "保留", "完了", "中止"]
    reason: NotRequired[str]
    result: NotRequired[str]
    body: NotRequired[str]


class ResearchItem(ItemBase):
    """research.yaml の項目。"""

    question: str
    conclusion: NotRequired[str]
    aliases: NotRequired[list[str]]
    description: NotRequired[str]
    body: NotRequired[str]
    withdrawn: NotRequired[bool]
    reason: NotRequired[str]


class ExternalSource(TypedDict):
    """資料の external（YAML に記載する配信元・ブランチ・パス）。"""

    source: str
    ref: str
    path: str


class DocItem(ItemBase):
    """docs.yaml の項目。

    body か external のどちらかを持つこと（スキーマの oneOf）は型で表さず、スキーマの検証に任せる。
    """

    doc_type: str
    status: Literal["下書き", "確認中", "完成"]
    aliases: NotRequired[list[str]]
    description: NotRequired[str]
    body: NotRequired[str]
    external: NotRequired[ExternalSource]
    withdrawn: NotRequired[bool]
    reason: NotRequired[str]


class TermItem(ItemBase):
    """terms.yaml の項目。"""

    meaning: str
    aliases: NotRequired[list[str]]
    avoid: NotRequired[list[str]]
    body: NotRequired[str]
    withdrawn: NotRequired[bool]
    reason: NotRequired[str]
    source_doc: NotRequired[str]
    renamed_from: NotRequired[list[str]]


class NoteItem(ItemBase):
    """notes.yaml の項目。"""

    content: str
    body: NotRequired[str]
    withdrawn: NotRequired[bool]
    reason: NotRequired[str]


class LogItem(ItemBase):
    """logs.yaml の項目。"""

    date: str
    body: NotRequired[str]
    withdrawn: NotRequired[bool]
    reason: NotRequired[str]


# 種類を問わない処理は Item のまま扱い、種類ごとのキーを参照する処理は種類ごとの型で受ける
type Item = DecisionItem | TaskItem | ResearchItem | DocItem | TermItem | NoteItem | LogItem


# --- 設定（settings.schema.json） ---


class FlowSource(TypedDict):
    """設定の flow（進め方ガイドの場所）。"""

    source: str
    doc: str


class DisplaySettings(TypedDict):
    """設定の display。"""

    visible_kinds: NotRequired[
        list[Literal["decisions", "tasks", "research", "docs", "terms", "notes", "logs"]]
    ]


class TranscriptionSettings(TypedDict):
    """設定の transcription。"""

    preset: NotRequired[str | None]


# 設定の mdmark の、本文の動画と画像の設定（キーが Python の識別子でないため、関数の構文で定義する）
MdmarkMediaSettings = TypedDict("MdmarkMediaSettings", {"max-height": NotRequired[str]})


class MdmarkSettings(TypedDict):
    """設定の mdmark。"""

    version: NotRequired[str]
    map: NotRequired[dict[str, object]]
    media: NotRequired[MdmarkMediaSettings]


class FeedbackCheckSettings(TypedDict):
    """設定の feedback_check。"""

    # 指摘の登録漏れの確認が有効か
    enabled: bool


class PresetCondition(TypedDict):
    """プリセットの条件の 1 件。"""

    field: Literal["tags"]
    op: Literal["eq", "ne"]
    values: list[str]
    match: NotRequired[Literal["any", "all"]]


type PresetFilter = PresetCondition | PresetAnd | PresetOr | PresetNot

# キーが予約語のため、関数の構文で作る
PresetAnd = TypedDict("PresetAnd", {"and": list[PresetFilter]})
PresetOr = TypedDict("PresetOr", {"or": list[PresetFilter]})
PresetNot = TypedDict("PresetNot", {"not": PresetFilter})


class Preset(TypedDict):
    """設定の presets[] の 1 件。"""

    name: str
    description: NotRequired[str]
    filter: PresetFilter


class Settings(TypedDict):
    """config.yaml の設定。

    YAML として取得できない・辞書でない config.yaml は空の辞書として扱うため、summary も NotRequired にする。
    """

    id: NotRequired[str]
    flow: NotRequired[FlowSource]
    links: NotRequired[list[Link]]
    summary: NotRequired[str]
    description: NotRequired[str]
    history_limit: NotRequired[int]
    display: NotRequired[DisplaySettings]
    transcription: NotRequired[TranscriptionSettings]
    mdmark: NotRequired[MdmarkSettings]
    presets: NotRequired[list[Preset]]
    # 圧縮の後に注入する文書のパスの並び（相対パスはワークスペースの直下から）
    compact_docs: NotRequired[list[str]]
    feedback_check: NotRequired[FeedbackCheckSettings]


# --- スレッド（threads.schema.json） ---


class LocationRecord(TypedDict):
    """スレッドの loc（本文か値の箇所）。"""

    kind: Literal["body", "value"]
    key: NotRequired[str]
    quote: str
    prefix: str
    suffix: str


class PublishedValuesRecord(TypedDict):
    """スレッドの published_values（公開した時点の値）。"""

    summary: str | None
    tags: list[str]


class PostFeedbackRecord(TypedDict):
    """スレッドの posts[].feedback。"""

    # 未指定・タスクに登録した・登録する指摘が無い
    status: Literal["pending", "registered", "none"]
    # 登録したタスクの ID（registered のみ）
    tasks: NotRequired[list[str]]
    # 指定した日時（pending は持たない）
    at: NotRequired[str]


class ThreadPostRecord(TypedDict):
    """スレッドの posts[] の 1 件。"""

    id: str
    author: Literal["user", "ai"]
    body: str
    created: str
    read: bool
    seen: bool
    taken: NotRequired[str | None]
    comment: NotRequired[str]
    published: NotRequired[bool]
    feedback: NotRequired[PostFeedbackRecord]


class ThreadEventRecord(TypedDict):
    """スレッドの events[] の 1 件。"""

    kind: Literal["closed", "reopened"]
    author: Literal["user", "ai"]
    reason: str | None
    created: str
    published: NotRequired[bool]


class ThreadKeepRecord(TypedDict):
    """スレッドの keep（オープンのまま残すと決めた指定）。"""

    author: Literal["user", "ai"]
    reason: str | None
    created: str
    last_post: str
    published: NotRequired[bool]


class ThreadRecord(TypedDict):
    """threads.yaml の items[] の 1 件。"""

    id: str
    status: Literal["open", "closed"]
    tags: list[str]
    summary: str | None
    target: NotRequired[str]
    loc: NotRequired[LocationRecord]
    published: NotRequired[bool]
    published_values: NotRequired[PublishedValuesRecord]
    posts: list[ThreadPostRecord]
    events: list[ThreadEventRecord]
    keep: NotRequired[ThreadKeepRecord]


# --- 保存待ちの編集（edits.schema.json） ---


class EditRecord(TypedDict):
    """edits.yaml の items[] の 1 件。

    value・before は編集の種類ごとに値の型が異なり、スキーマも型を定めないため object にする。
    """

    id: str
    target: str
    op: Literal[
        "set",
        "option-add",
        "option-edit",
        "option-remove",
        "adopt",
        "item-add",
        "item-remove",
        "setting",
    ]
    key: NotRequired[str | None]
    value: NotRequired[object]
    before: NotRequired[object]
    base: NotRequired[str | None]
    # CLAUDE.md への編集のみが持つ、溜めたときの実体の絶対パス（キーは `real_path` のみ）
    file: NotRequired[dict[str, str]]
    created: str


class EditsFileRecord(TypedDict):
    """edits.yaml の全体。"""

    seq: int
    new_seq: int
    items: list[EditRecord]
