"""body_check.py（点検待ちの本文の点検・プレビューに出る警告の選別・結果の確定）の単体テスト。"""

from __future__ import annotations

import itertools
import logging
import re
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml
from mindstella.features.checks import body_check
from mindstella.features.checks.body_check import BodyInspection, InspectedBody
from mindstella.integrations.mdmark.mdmark_cli import (
    CliFailedError,
    CliIssue,
    CliUnavailableError,
    MdmarkCli,
)
from mindstella.shared.text_serve import TEXT_MAX_BYTES

from json_values import as_dict

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from mindstella.features.history.history import BodyWarning

    from fixture_types import MakeItem, MakeWorkspace

# このファイルを基準にしたリポジトリの直下
REPO_ROOT = Path(__file__).resolve().parents[5]

VERSION = "0.17.2"

# 実行しない CLI（check を差し替えるため、パスは存在しなくてよい）
CLI = MdmarkCli(node="/bin/node", script=Path("/cli.js"))

# ワークスペースの設定の mdmark.map
MAP_SETTINGS: dict[str, object] = {"icons": {"box": "<svg/>"}}

INCOMPLETE_EVENT = "mindstella.commit.body_check_incomplete"


class _FakeCheck:
    """呼ばれた引数と設定ファイルの中身を記録し、`check --text` と `check --config` で返却する行を分ける。"""

    def __init__(
        self,
        *,
        text: Callable[[str], list[CliIssue]] = lambda _: [],
        config: Callable[[], list[CliIssue]] = list,
    ) -> None:
        """本文を受け取る関数と、取り込み先の点検の関数を持つ。"""
        self.configs: list[dict[str, object]] = []
        self.folders: list[Path] = []
        self.linked: list[list[str]] = []
        self._text = text
        self._config = config

    def __call__(
        self, _cli: MdmarkCli, args: Sequence[str], *, cwd: Path, timeout_sec: float, stdin: str = ""
    ) -> list[CliIssue]:
        """設定ファイルを記録し、引数の種類で返却する行を分ける。"""
        assert timeout_sec > 0
        config_path = cwd / args[args.index("--config") + 1]
        self.folders.append(cwd)
        self.linked.append(sorted(path.name for path in cwd.iterdir() if path.is_symlink()))
        loaded = cast("object", yaml.safe_load(config_path.read_text(encoding="utf-8")))
        self.configs.append(as_dict(loaded))
        return self._text(stdin) if "--text" in args else self._config()


def _prepare(_state_root: Path, version: str) -> MdmarkCli:
    """取得済みの CLI を返却する。"""
    assert version == VERSION
    return CLI


def _resolve(_version: str | None) -> str:
    """設定のバージョンによらず、完全なバージョンを返却する。"""
    return VERSION


def _never_prepare(*_args: object) -> MdmarkCli:
    """呼ばれたらテストを失敗させる。"""
    msg = "CLI を用意しました"
    raise AssertionError(msg)


def _never_check(*_args: object, **_kwargs: object) -> list[CliIssue]:
    """呼ばれたらテストを失敗させる。"""
    msg = "CLI を呼びました"
    raise AssertionError(msg)


def _spots(warnings: Sequence[BodyWarning]) -> list[tuple[str, str, int]]:
    """警告の項目の ID・ファイル・行を並べる。"""
    return [(warning["id"], warning["file"], warning["line"]) for warning in warnings]


def _warning(item_id: str, line: int, message: str = "誤り") -> BodyWarning:
    """項目の本文の警告を作る。"""
    return {"id": item_id, "file": f"docs/{item_id}.mark.md", "line": line, "message": message}


def _inspected(
    item_id: str,
    text: str = "本文\n",
    *,
    warnings: tuple[BodyWarning, ...] = (),
    finished: bool = True,
    files: dict[str, str | None] | None = None,
) -> InspectedBody:
    """点検した本文を作る。"""
    path = f"docs/{item_id}.mark.md"
    return InspectedBody(
        id=item_id,
        path=path,
        files={path: text, **(files or {})},
        markers=frozenset(),
        warnings=warnings,
        finished=finished,
    )


def _inspection(
    *bodies: InspectedBody,
    waiting: tuple[str, ...] | None = None,
    unavailable: str | None = None,
    failed: str | None = None,
) -> BodyInspection:
    """点検した本文から、鍵を取る前の点検の結果を作る。"""
    return BodyInspection(
        waiting=tuple(body.id for body in bodies) if waiting is None else waiting,
        bodies=bodies,
        unavailable=unavailable,
        failed=failed,
        version=VERSION,
    )


def _events(caplog: pytest.LogCaptureFixture, name: str) -> list[logging.LogRecord]:
    """イベント名の記録のみを返却する。"""
    return [record for record in caplog.records if record.getMessage().split(" ")[0] == name]


def test_inspect_bodies(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """2 種類の点検の警告を、本文ごとに集める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        settings={**valid_settings, "mdmark": {"version": "v0.17.2", "map": MAP_SETTINGS}},
        bodies={
            "A-1.mark.md": '壊れた行\n\n<!-- include: {"path": "A-2.mark.md#無い見出し"} -->\n',
            "A-2.mark.md": "正しい本文\n",
        },
    )
    check = _FakeCheck(
        text=lambda markdown: [CliIssue(file="-", line=1, kind="syntax_warning", message="記法の誤り")]
        if markdown.startswith("壊れた行")
        else [],
        config=lambda: [
            CliIssue(file="docs/A-1.mark.md", line=3, kind="include_target_missing", message="見出しが無い")
        ],
    )
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1", "A-2"], state_root=tmp_path / "state", resolve=_resolve, prepare=_prepare, check=check
    )
    # 検証
    first, second = result.bodies
    assert _spots(first.warnings) == [("A-1", "docs/A-1.mark.md", 1), ("A-1", "docs/A-1.mark.md", 3)]
    assert second.warnings == ()
    assert (first.finished, second.finished) == (True, True)
    assert (result.waiting, result.unavailable, result.failed, result.version) == (
        ("A-1", "A-2"),
        None,
        None,
        VERSION,
    )
    assert len(check.configs) == 3
    assert [config["features"] for config in check.configs] == [body_check.PREVIEW_FEATURES] * 3
    assert [config["check"] for config in check.configs] == [{"map": {"idLinks": {"mode": "warn"}}}] * 3
    assert [config["map"] for config in check.configs] == [MAP_SETTINGS] * 3
    assert check.configs[0]["build"] == {
        "include": ["docs/A-1.mark.md", "docs/A-2.mark.md"],
        "out": "out.html",
    }
    assert not any(folder.exists() for folder in check.folders)


@pytest.mark.parametrize(
    "waiting",
    [
        pytest.param([], id="empty"),
        pytest.param(["A-1"], id="html"),
        pytest.param(["A-9"], id="removed"),
    ],
)
def test_inspect_bodies_when_nothing_to_check(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, waiting: list[str]
) -> None:
    """点検する本文が無ければ CLI を用意しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": "<!DOCTYPE html><p>a</p>"}
    )
    # 実行
    result = body_check.inspect_bodies(
        root,
        waiting,
        state_root=tmp_path / "state",
        resolve=_resolve,
        prepare=_never_prepare,
        check=_never_check,
    )
    # 検証
    assert (result.waiting, result.bodies) == (tuple(waiting), ())


def _prepare_unavailable(*_args: object) -> MdmarkCli:
    """CLI を使用できない端末とする。"""
    msg = "node が見つかりません"
    raise CliUnavailableError(msg)


def _prepare_failed(*_args: object) -> MdmarkCli:
    """CLI を取得できないとする。"""
    msg = "取得できません"
    raise CliFailedError(msg)


@pytest.mark.parametrize(
    ("prepare", "ref", "unavailable", "failed"),
    [
        pytest.param(_prepare_unavailable, VERSION, True, False, id="unavailable"),
        pytest.param(_prepare_failed, VERSION, False, True, id="install-failed"),
        pytest.param(_never_prepare, "develop", False, True, id="unresolved"),
    ],
)
def test_inspect_bodies_when_cli_missing(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    prepare: Callable[[Path, str], MdmarkCli],
    ref: str,
    *,
    unavailable: bool,
    failed: bool,
) -> None:
    """CLI を使用できない場合も、取り込み先の点検の結果を返却する（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"), bodies={"A-1.mark.md": '<!-- include: {"path": "../evidence/a.md"} -->\n'}
    )
    # 実行
    result = body_check.inspect_bodies(
        root,
        ["A-1"],
        state_root=tmp_path / "state",
        resolve=lambda _: ref,
        prepare=prepare,
        check=_never_check,
    )
    # 検証
    assert _spots(result.bodies[0].warnings) == [("A-1", "docs/A-1.mark.md", 1)]
    assert result.bodies[0].finished is False
    assert (bool(result.unavailable), bool(result.failed)) == (unavailable, failed)


def _fail_first_text(markdown: str) -> list[CliIssue]:
    """A-1 の本文の点検のみ失敗する。"""
    if markdown == "一つ目\n":
        msg = "時間切れ"
        raise CliFailedError(msg)
    return []


def _fail_config() -> list[CliIssue]:
    """取り込み先の点検を失敗させる。"""
    msg = "時間切れ"
    raise CliFailedError(msg)


@pytest.mark.parametrize(
    ("check", "expected"),
    [
        pytest.param(_FakeCheck(text=_fail_first_text), [False, True], id="text"),
        pytest.param(_FakeCheck(config=_fail_config), [False, False], id="config"),
    ],
)
def test_inspect_bodies_when_check_failed(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, check: _FakeCheck, expected: list[bool]
) -> None:
    """点検を終えられなかった本文のみ finished を偽にする（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"), make_item("A-2"), bodies={"A-1.mark.md": "一つ目\n", "A-2.mark.md": "二つ目\n"}
    )
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1", "A-2"], state_root=tmp_path / "state", resolve=_resolve, prepare=_prepare, check=check
    )
    # 検証
    assert [body.finished for body in result.bodies] == expected
    assert result.failed == "時間切れ"


def test_inspect_bodies_when_total_timeout(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """全体の上限を過ぎたら、残りの点検を始めない（異常系）。"""
    # 準備: 4 件の本文と取り込み先の点検が全て始まった時点で、時計を上限の後へ進める
    ids = ["A-1", "A-2", "A-3", "A-4", "A-5", "A-6"]
    root = make_workspace(
        *(make_item(item_id) for item_id in ids), bodies={f"{item_id}.mark.md": f"{item_id}\n" for item_id in ids}
    )
    clock = [1000.0]
    started = threading.Barrier(5, action=lambda: clock.__setitem__(0, 1060.0), timeout=10)

    def _wait() -> list[CliIssue]:
        """5 つの点検が始まるまで待つ。"""
        started.wait()
        return []

    # 実行
    result = body_check.inspect_bodies(
        root,
        ids,
        state_root=tmp_path / "state",
        resolve=_resolve,
        prepare=_prepare,
        check=_FakeCheck(text=lambda _: _wait(), config=_wait),
        monotonic=lambda: clock[0],
    )
    # 検証
    assert [body.finished for body in result.bodies] == [True, True, True, True, False, False]
    assert result.failed


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [
        pytest.param(0.0, "設定のキー: mdmark.text_check.timeout_sec", id="each_limit"),
        pytest.param(55.0, "設定のキー: mdmark.commit_check.timeout_sec", id="total_limit"),
    ],
)
def test_inspect_bodies_when_check_timeout(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, elapsed: float, expected: str
) -> None:
    """時間切れの理由に、先に来た上限のキーを示す（異常系）。"""
    # 準備: 全体の期限を決めた後に、時計を elapsed 秒進める
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "A-1\n"})
    times = itertools.chain([1000.0], itertools.repeat(1000.0 + elapsed))

    def _time_out(_: str) -> list[CliIssue]:
        """時間切れの失敗を送出する。"""
        msg = "時間切れ"
        raise CliFailedError(msg) from subprocess.TimeoutExpired("mdmark", 5)

    # 実行
    result = body_check.inspect_bodies(
        root,
        ["A-1"],
        state_root=tmp_path / "state",
        resolve=_resolve,
        prepare=_prepare,
        check=_FakeCheck(text=_time_out, config=list),
        monotonic=lambda: next(times),
    )
    # 検証
    assert expected in (result.failed or "")


def test_inspect_bodies_when_include_not_shown(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """単独のマーカーでない行の取り込みの報告を採用しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        bodies={"A-1.mark.md": '文 <!-- include: {"path": "../files/none.txt"} --> 文\n\n別の行\n'},
    )
    check = _FakeCheck(
        config=lambda: [
            CliIssue(file="docs/A-1.mark.md", line=1, kind="include_target_missing", message="無い"),
            CliIssue(file="docs/A-1.mark.md", line=3, kind="syntax_warning", message="記法の誤り"),
        ]
    )
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1"], state_root=tmp_path / "state", resolve=_resolve, prepare=_prepare, check=check
    )
    # 検証
    assert result.bodies[0].warnings == ()
    assert result.bodies[0].finished is True


@pytest.mark.parametrize(
    "raw_files",
    [
        pytest.param({"docs.yaml": "items: [\n"}, id="yaml"),
        pytest.param({"docs.yaml": "items: {}\n"}, id="items"),
        pytest.param({"docs.yaml": "items:\n  - {title: 題}\n"}, id="no-id"),
        pytest.param({"docs.yaml": "items:\n  - {id: [A-1]}\n"}, id="id-list"),
        pytest.param({"docs.yaml": "items:\n  - {id: {a: 1}}\n"}, id="id-dict"),
        pytest.param({"docs.yaml": "items:\n  - {id: A-1, body: [a]}\n"}, id="body"),
    ],
)
def test_inspect_bodies_when_record_broken(
    tmp_path: Path, make_workspace: MakeWorkspace, raw_files: dict[str, str]
) -> None:
    """本文を参照できない崩れた記録では、理由を持って返却する（異常系）。"""
    # 準備
    root = make_workspace(raw_files=raw_files, bodies={"A-1.mark.md": "本文\n"})
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1"], state_root=tmp_path / "state", resolve=_resolve, prepare=_never_prepare, check=_never_check
    )
    # 検証
    assert (result.waiting, result.bodies) == (("A-1",), ())
    assert result.failed


@pytest.mark.parametrize("name", [pytest.param("docs/A-1.mark.md", id="body"), pytest.param(".mindstella/docs.yaml", id="yaml")])
def test_inspect_bodies_when_not_utf8(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, name: str
) -> None:
    """UTF-8 として読み込めないファイルでも例外を送出しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    (root / name).write_bytes(b"\x89PNG\r\n")
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1"], state_root=tmp_path / "state", resolve=_resolve, prepare=_never_prepare, check=_never_check
    )
    # 検証
    assert result.bodies == ()
    assert result.failed


@pytest.mark.parametrize(
    "config",
    [
        pytest.param("mdmark: v0.17.2\n", id="mdmark"),
        pytest.param("mdmark: {version: 1}\n", id="version"),
        pytest.param("mdmark: {map: [a]}\n", id="map"),
        pytest.param("mdmark: [\n", id="yaml"),
    ],
)
def test_inspect_bodies_when_settings_broken(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, config: str
) -> None:
    """設定の型が合わなければ、取り込み先の点検の結果のみを返却する（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        raw_files={"config.yaml": config},
        bodies={"A-1.mark.md": '<!-- include: {"path": "none.md"} -->\n'},
    )
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1"], state_root=tmp_path / "state", resolve=_resolve, prepare=_never_prepare, check=_never_check
    )
    # 検証
    assert _spots(result.bodies[0].warnings) == [("A-1", "docs/A-1.mark.md", 1)]
    assert result.bodies[0].finished is False
    assert result.failed


@pytest.mark.parametrize(
    "broken", [pytest.param("title: ID の無い項目", id="no-id"), pytest.param("id: [A-1]", id="id-list")]
)
def test_inspect_bodies_when_other_item_broken(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, broken: str
) -> None:
    """ほかの項目が崩れていても、参照できる本文は点検する（正常系）。"""
    # 準備
    raw = f"items:\n  - {{{broken}}}\n  - {{id: A-1, body: ../docs/A-1.mark.md}}\n"
    root = make_workspace(make_item("D-1"), raw_files={"docs.yaml": raw}, bodies={"A-1.mark.md": "本文\n"})
    # 実行
    result = body_check.inspect_bodies(
        root, ["A-1"], state_root=tmp_path / "state", resolve=_resolve, prepare=_prepare, check=_FakeCheck()
    )
    # 検証
    assert [(body.id, body.finished) for body in result.bodies] == [("A-1", True)]
    assert result.failed is None


def test_preview_features_match_frontend() -> None:
    """機能のオン・オフがプレビューと一致する（正常系）。"""
    # 準備
    source = (REPO_ROOT / "frontend/src/shared/core/body-links.ts").read_text(encoding="utf-8")
    block = re.search(r"const MDMARK_FEATURES[^{]*\{(.*?)\n\};", source, re.DOTALL)
    assert block is not None
    # 実行
    found = cast("list[tuple[str, str]]", re.findall(r'"?([a-z-]+)"?: (true|false),', block[1]))
    features = {name: value == "true" for name, value in found}
    # 検証
    assert {**features, "table": True} == body_check.PREVIEW_FEATURES


def test_settle_inspection(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """変わっていない本文の警告を使用し、点検を終えた本文を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-10"), make_item("A-2"), bodies={"A-10.mark.md": "本文\n", "A-2.mark.md": "本文\n"}
    )
    inspection = _inspection(
        _inspected("A-10", warnings=(_warning("A-10", 5), _warning("A-10", 2))),
        _inspected("A-2", warnings=(_warning("A-2", 9),)),
    )
    # 実行
    outcome = body_check.settle_inspection(root, inspection, ["A-10", "A-2"], force=False)
    # 検証
    assert (outcome.status, outcome.reason) == ("checked", None)
    assert [(warning["id"], warning["line"]) for warning in outcome.warnings] == [
        ("A-2", 9),
        ("A-10", 2),
        ("A-10", 5),
    ]
    assert outcome.finished == {"A-10", "A-2"}


@pytest.mark.parametrize("force", [pytest.param(False, id="normal"), pytest.param(True, id="forced")])
@pytest.mark.parametrize(
    ("name", "files"),
    [
        pytest.param("A-1.mark.md", {}, id="body"),
        pytest.param("part.md", {"docs/part.md": "前の取り込み先\n"}, id="include"),
        pytest.param("new.md", {"docs/new.md": None}, id="created"),
    ],
)
def test_settle_inspection_when_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    caplog: pytest.LogCaptureFixture,
    name: str,
    files: dict[str, str | None],
    *,
    force: bool,
) -> None:
    """点検の間に変わった本文の警告を使用せず、強制でも残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"), bodies={"A-1.mark.md": "本文\n", "part.md": "前の取り込み先\n", name: "変わった中身\n"}
    )
    inspection = _inspection(_inspected("A-1", warnings=(_warning("A-1", 1),), files=files))
    # 実行
    with caplog.at_level(logging.WARNING):
        outcome = body_check.settle_inspection(root, inspection, ["A-1"], force=force)
    # 検証
    assert (outcome.status, outcome.warnings, outcome.finished) == ("failed", (), frozenset())
    assert outcome.reason
    events = _events(caplog, INCOMPLETE_EVENT)
    assert len(events) == 1
    assert f"status=failed reason={outcome.reason} mdmark_version=0.17.2 unfinished=1" in events[0].getMessage()


@pytest.mark.parametrize(
    ("waiting", "status", "finished"),
    [
        pytest.param(["A-1", "A-2"], "failed", {"A-1"}, id="added"),
        pytest.param([], "checked", set[str](), id="removed"),
    ],
)
def test_settle_inspection_when_waiting_changed(
    make_workspace: MakeWorkspace, make_item: MakeItem, waiting: list[str], status: str, finished: set[str]
) -> None:
    """点検の間に追加・削除された点検待ちを扱う（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"), make_item("A-2"), bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "本文\n"}
    )
    inspection = _inspection(_inspected("A-1", warnings=(_warning("A-1", 1),)))
    # 実行
    outcome = body_check.settle_inspection(root, inspection, waiting, force=False)
    # 検証
    assert outcome.status == status
    assert outcome.finished == finished
    assert [warning["id"] for warning in outcome.warnings] == sorted(finished)


@pytest.mark.parametrize(
    ("inspection", "force", "status", "finished"),
    [
        pytest.param(
            _inspection(_inspected("A-1", finished=False), unavailable="node が見つかりません"),
            False,
            "unavailable",
            {"A-1"},
            id="unavailable",
        ),
        pytest.param(
            _inspection(_inspected("A-1", finished=False), failed="時間切れ"), False, "failed", set[str](), id="failed"
        ),
        pytest.param(
            _inspection(_inspected("A-1", finished=False), failed="時間切れ"), True, "failed", {"A-1"}, id="forced"
        ),
        pytest.param(_inspection(), False, "none", set[str](), id="nothing"),
    ],
)
def test_settle_inspection_when_incomplete(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    inspection: BodyInspection,
    status: str,
    finished: set[str],
    *,
    force: bool,
) -> None:
    """点検を終えられなかった理由で、点検待ちに残すかを分ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    # 実行
    outcome = body_check.settle_inspection(root, inspection, list(inspection.waiting), force=force)
    # 検証
    assert outcome.status == status
    assert outcome.reason == (inspection.unavailable or inspection.failed)
    assert outcome.finished == finished


@pytest.mark.parametrize("force", [pytest.param(False, id="normal"), pytest.param(True, id="forced")])
@pytest.mark.parametrize(
    ("name", "data"),
    [
        pytest.param(".mindstella/docs.yaml", b"items: [\n", id="yaml"),
        pytest.param(".mindstella/docs.yaml", b"items:\n  - {title: a}\n", id="no-id"),
        pytest.param(".mindstella/docs.yaml", b"\x89PNG\r\n", id="yaml-not-utf8"),
        pytest.param("docs/A-1.mark.md", b"\x89PNG\r\n", id="body-not-utf8"),
    ],
)
def test_settle_inspection_when_record_broken(
    make_workspace: MakeWorkspace, make_item: MakeItem, name: str, data: bytes, *, force: bool
) -> None:
    """記録を読み込めなければ、強制でも点検待ちに残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    (root / name).write_bytes(data)
    inspection = _inspection(waiting=("A-1",), failed="読み込めません")
    # 実行
    outcome = body_check.settle_inspection(root, inspection, ["A-1"], force=force)
    # 検証
    assert (outcome.status, outcome.reason) == ("failed", "読み込めません")
    assert outcome.finished == frozenset()


@pytest.mark.parametrize(
    ("count", "line_count", "last"),
    [
        pytest.param(50, 50, "A-1: docs/A-1.mark.md:50: 誤り", id="limit"),
        pytest.param(51, 51, "ほか 1 件", id="over"),
    ],
)
def test_warning_lines(count: int, line_count: int, last: str) -> None:
    """上限を超えた分を件数にする（正常系）。"""
    # 準備
    warnings = [_warning("A-1", line) for line in range(1, count + 1)]
    # 実行
    lines = body_check.warning_lines(warnings)
    # 検証
    assert len(lines) == line_count
    assert lines[0] == "A-1: docs/A-1.mark.md:1: 誤り"
    assert lines[-1] == last


@pytest.mark.parametrize(
    ("marker_path", "expected"),
    [
        pytest.param("../evidence/a.md", [("docs/A-1.mark.md", 3)], id="outside"),
        pytest.param("b.md", [("docs/A-1.mark.md", 3)], id="missing"),
        pytest.param("../files/large.txt", [("docs/A-1.mark.md", 3)], id="too-large"),
        pytest.param("../files/image.png", [("docs/A-1.mark.md", 3)], id="not-text"),
        pytest.param("parts/a.mark.md", [("docs/parts/a.mark.md", 2)], id="nested"),
        pytest.param("../files/a.txt", [], id="ok"),
    ],
)
def test_inspect_includes(
    make_workspace: MakeWorkspace, make_item: MakeItem, marker_path: str, expected: list[tuple[str, int]]
) -> None:
    """取得できない取り込み先を、記載したファイルの行で警告にする（正常系）。"""
    # 準備
    markdown = f'# 題\n\n<!-- include: {{"path": "{marker_path}"}} -->\n'
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": markdown})
    for folder in ("evidence", "files", "docs/parts"):
        (root / folder).mkdir()
    (root / "evidence/a.md").write_text("根拠\n", encoding="utf-8")
    (root / "files/a.txt").write_text("文\n", encoding="utf-8")
    (root / "files/large.txt").write_bytes(b"a" * (TEXT_MAX_BYTES + 1))
    (root / "files/image.png").write_bytes(b"\x89PNG\r\n")
    (root / "docs/parts/a.mark.md").write_text('文\n<!-- include: {"path": "none.md"} -->\n', encoding="utf-8")
    # 実行
    body = body_check._inspect_includes(root, "A-1", "docs/A-1.mark.md", markdown)
    # 検証
    assert _spots(body.warnings) == [("A-1", file, line) for file, line in expected]
    assert ("docs/A-1.mark.md", 3) in body.markers
    assert body.files["docs/A-1.mark.md"] == markdown
    assert body.finished is False


def _include(path: str) -> str:
    """取り込みのマーカーのみの行を作る。"""
    return f'<!-- include: {{"path": "{path}"}} -->\n'


@pytest.mark.parametrize(
    ("files", "count"),
    [
        pytest.param({"A-1.mark.md": _include("a.md"), "a.md": _include("A-1.mark.md")}, 1, id="circular"),
        pytest.param({"A-1.mark.md": _include("A-1.mark.md")}, 1, id="self"),
        pytest.param(
            {
                "A-1.mark.md": _include("a.md") + "\n" + _include("b.md"),
                "a.md": _include("c.md"),
                "b.md": _include("c.md"),
                "c.md": "共通\n",
            },
            0,
            id="twice",
        ),
    ],
)
def test_inspect_includes_when_circular(
    make_workspace: MakeWorkspace, make_item: MakeItem, files: dict[str, str], count: int
) -> None:
    """循環のみを警告にし、同じファイルの 2 回の取り込みは警告にしない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies=files)
    # 実行
    body = body_check._inspect_includes(root, "A-1", "docs/A-1.mark.md", files["A-1.mark.md"])
    # 検証
    assert len(body.warnings) == count
    assert set(body.files) == {f"docs/{name}" for name in files}


@pytest.mark.parametrize(
    ("kind", "line", "expected"),
    [
        pytest.param("syntax_warning", "文", True, id="syntax_warning"),
        pytest.param("unknown_mark", "<!-- a -->", False, id="unknown_mark"),
        pytest.param("unknown_mark_arg", "<!-- table: b -->", False, id="unknown_mark_arg"),
        pytest.param("mark_option_unapplied", "<!-- table: b -->", False, id="mark_option_unapplied"),
        pytest.param("map_unknown_key", '<!-- map: {"a": 1} -->', False, id="map-start"),
        pytest.param("map_unknown_key", '<!-- map-data: {"a": 1} -->', True, id="map-data"),
        pytest.param("legacy_mark", "> - <!-- section: closed -->", True, id="legacy-sole"),
        pytest.param("legacy_mark", "文 <!-- table: data --> 文", False, id="legacy-inline"),
        pytest.param("legacy_mark", "<div>", False, id="legacy-html"),
        pytest.param("legacy_mark", "文 <!-- features: -table --> 文", True, id="legacy-features"),
    ],
)
def test_is_shown(kind: str, line: str, *, expected: bool) -> None:
    """種類と行の中身で、プレビューに出る警告を選ぶ（正常系）。"""
    # 準備
    issue = CliIssue(file="-", line=2, kind=kind, message="誤り")
    # 実行
    shown = body_check._is_shown(issue, ["前の行", line], version=VERSION)
    # 検証
    assert shown is expected


def test_is_shown_when_unknown_kind(caplog: pytest.LogCaptureFixture) -> None:
    """表に無い種類は数えずにログに残す（正常系）。"""
    # 準備
    issue = CliIssue(file="-", line=1, kind="future_kind", message="誤り")
    # 実行
    with caplog.at_level(logging.WARNING):
        shown = body_check._is_shown(issue, ["文"], version=VERSION)
    # 検証
    assert shown is False
    assert [record.getMessage() for record in caplog.records] == [
        "mindstella.commit.body_check_unknown_kind kind=future_kind mdmark_version=0.17.2"
    ]
