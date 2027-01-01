"""external_docs.py（外部の資料の登録・取得・取得の結果の保持・見回り）の単体テスト。"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Literal, Protocol, cast

import pytest
import yaml

from fakes import ignoring_args
from json_values import as_dict, as_dicts
from mindstella.features import external_docs
from mindstella.features.external_docs import (
    ExternalRef,
    ExternalResult,
    ExternalResultCache,
    ExternalWatcher,
)
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import DocMissingError, ProjectIndexError
from mindstella.server import wiring
from mindstella.shared import store
from mindstella.shared.errors import (
    ArgumentError,
    ExternalDocNotFoundError,
    ExternalDocWithoutBodyError,
    ItemReferencedError,
    NotExternalDocError,
    ProjectIndexUnavailableError,
    WriteFailedError,
)
from mindstella.shared.workspace_id import workspace_id_of
from wait_helpers import set_defaults
from workspace_fixtures import RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fixture_types import FailingReplace, MakeItem, MakeWorkspace, SnapshotTree

# 外部の資料の見回りを記録するロガーの名前
LOGGER_NAME = "mindstella.external_docs"

# 見回りのスレッドを待つ上限秒数と、確認する間隔
WAIT_TIMEOUT_SEC = 10.0
WAIT_POLL_SEC = 0.01

# 重ねた確認が待ち始めるまで置く秒数
OVERLAP_WAIT_SEC = 0.2


class MakeWatcher(Protocol):
    """見回りと停止のマーカーを作る関数（fixture `make_watcher`）。"""

    def __call__(
        self,
        *,
        targets: Callable[[], dict[tuple[str, str], list[Path]]],
        on_changed: Callable[[str, str], None],
        heads: Callable[[str], dict[str, str]],
        interval: float,
    ) -> tuple[ExternalWatcher, threading.Event]:
        """引き渡した関数と間隔で見回りを作る。"""
        ...

# 依頼がなければ見回らないよう、テストの間に過ぎない見回りの間隔
LONG_INTERVAL_SEC = 60.0

# project-index のポート（偽に差し替えるので、どこにもつながない）
PI_PORT = 18786

# 直コミットの前提が足りないときの write_docs のエラーの本文
BRANCH_NOT_ALLOWED = "BranchNotAllowedError: 直コミットを許可していないブランチです"

# ext/develop/docs/a.md を指す外部の文書の指定
EXT_A = ExternalRef(source="ext", ref="develop", path="docs/a.md")


def _external(source: str = "ext", ref: str = "develop", path: str = "docs/a.md") -> dict[str, str]:
    """資料の行の `external` を作る。"""
    return {"source": source, "ref": ref, "path": path}


def _external_item(make_item: MakeItem, item_id: str, **external: str) -> dict[str, object]:
    """`body` を持たず `external` を持つ外部の資料の行を作る。"""
    item = make_item(item_id, external=_external(**external))
    del item["body"]
    return item


def _ok(body: str = "x", **overrides: object) -> ExternalResult:
    """取得できた結果を作る。"""
    return replace(ExternalResult(status="ok", body=body, doc_id="D1", version="v1"), **overrides)


def _unreachable(error: str = "つながりません") -> ExternalResult:
    """配信元につながらなかった結果を作る。"""
    return ExternalResult(status="unreachable", error=error)


def _no_body(conversion_error: str | None = "exit 1", error: str = "本文を持たない文書です: docs/a.md") -> ExternalResult:
    """本文も変換の結果も持たない結果を作る。"""
    return ExternalResult(status="no_body", conversion_error=conversion_error, error=error)


def _missing(missing: Literal["source", "ref", "doc"] = "doc") -> ExternalResult:
    """文書・ブランチ・配信元が見つからなかった結果を作る。"""
    return ExternalResult(status="missing", missing=missing, error=f"{missing} がありません")


def _recording_fetch(
    calls: list[ExternalRef], results: Callable[[ExternalRef], ExternalResult]
) -> Callable[..., ExternalResult]:
    """呼ばれた外部の文書の指定を記録し、results の結果を返却する fetch を作る。"""

    def _fetch(ref: ExternalRef, *, port: int, cwd: Path | None = None) -> ExternalResult:
        calls.append(ref)
        return results(ref)

    return _fetch


def _counting_lock(calls: list[int]) -> Callable[[], contextlib.AbstractContextManager[None]]:
    """取った回数を数える、何もしない鍵を返却する関数を作る。"""

    def _lock() -> contextlib.AbstractContextManager[None]:
        calls.append(1)
        return contextlib.nullcontext()

    return _lock


def _read_docs(root: Path) -> list[dict[str, object]]:
    """ワークスペースの docs.yaml の items を読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8"))))["items"])


def _read_bytes(path: Path) -> bytes | None:
    """ファイルの中身を返却する（無ければ None）。"""
    return path.read_bytes() if path.is_file() else None


def _wait_until(condition: Callable[[], bool]) -> bool:
    """条件が真になるまで待ち、上限秒数までに真になったかを返却する。"""
    deadline = time.monotonic() + WAIT_TIMEOUT_SEC
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(WAIT_POLL_SEC)
    return condition()


@pytest.fixture
def make_watcher() -> Iterator[MakeWatcher]:
    """見回りと停止のマーカーを作る関数を返却し、テストの後に停止のマーカーを立てる。"""
    stops: list[threading.Event] = []

    def _make(
        *,
        targets: Callable[[], dict[tuple[str, str], list[Path]]],
        on_changed: Callable[[str, str], None],
        heads: Callable[[str], dict[str, str]],
        interval: float,
    ) -> tuple[ExternalWatcher, threading.Event]:
        """引き渡した関数と間隔で見回りを作る。"""
        stop = threading.Event()
        stops.append(stop)
        watcher = ExternalWatcher(targets=targets, on_changed=on_changed, heads=heads, interval=interval)
        return watcher, stop

    yield _make
    for stop in stops:
        stop.set()


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        pytest.param(
            {"id": "A-1", "external": {"source": "ext", "ref": "develop", "path": "a.md"}},
            ExternalRef(source="ext", ref="develop", path="a.md"),
            id="external",
        ),
        pytest.param({"id": "A-1", "body": "../docs/A-1.mark.md"}, None, id="body"),
    ],
)
def test_external_ref_of(item: dict[str, object], expected: ExternalRef | None) -> None:
    """external を持つ行だけ作る（正常系）。"""
    # 実行
    result = ExternalRef.of(store.as_item(item, "docs"))
    # 検証
    assert result == expected


def test_external_result_to_record() -> None:
    """画面に返すキーだけを持つ（正常系）。"""
    # 準備
    result = ExternalResult(
        status="ok", body="x", doc_id="D1", version="v1", error="記録しない", uncommittable="記録しない"
    )
    # 実行
    record = result.to_record()
    # 検証
    assert record == {
        "status": "ok",
        "missing": None,
        "body": "x",
        "body_format": None,
        "marked_body": None,
        "conversion_error": None,
    }


def test_external_result_cache(tmp_path: Path) -> None:
    """unreachable を保持せず、捨てる単位ごとに捨てる（正常系）。"""
    # 準備
    w1 = tmp_path / "w1"
    w2 = tmp_path / "w2"
    ext_a = ExternalRef(source="ext", ref="develop", path="a.md")
    ext_b = ExternalRef(source="ext", ref="develop", path="b.md")
    ext_main = ExternalRef(source="ext", ref="main", path="a.md")
    other = ExternalRef(source="other", ref="develop", path="a.md")
    cache = ExternalResultCache()
    cache.put(w1, ext_a, _ok(uncommittable=None), generation=cache.generation(ext_a))
    cache.put(w1, ext_b, _ok(), generation=cache.generation(ext_b))
    cache.put(w1, ext_main, _ok(), generation=cache.generation(ext_main))
    cache.put(w1, other, _unreachable(), generation=cache.generation(other))
    cache.put(w2, ext_a, _ok(uncommittable="BranchNotAllowedError: w2"), generation=cache.generation(ext_a))
    keys = [(w1, ext_a), (w1, ext_b), (w1, ext_main), (w1, other), (w2, ext_a)]
    # 実行
    w1_ext_a = cache.get(w1, ext_a)
    w2_ext_a = cache.get(w2, ext_a)
    after_put = [cache.get(root, ref) is not None for root, ref in keys]
    cache.discard(w1, ext_a)
    after_discard = [cache.get(root, ref) is not None for root, ref in keys]
    cache.discard_branch("ext", "develop")
    after_branch = [cache.get(root, ref) is not None for root, ref in keys]
    cache.clear()
    after_clear = [cache.get(root, ref) is not None for root, ref in keys]
    # 検証
    assert w1_ext_a is not None
    assert w1_ext_a.uncommittable is None
    assert w2_ext_a is not None
    assert w2_ext_a.uncommittable == "BranchNotAllowedError: w2"
    assert after_put == [True, True, True, False, True]
    assert after_discard == [False, True, True, False, True]
    assert after_branch == [False, False, True, False, False]
    assert after_clear == [False, False, False, False, False]


def _discard_nothing(cache: ExternalResultCache, root: Path) -> None:
    """結果を捨てない。"""


def _discard_ref(cache: ExternalResultCache, root: Path) -> None:
    """そのワークスペースの文書の結果を捨てる。"""
    cache.discard(root, EXT_A)


def _discard_branch(cache: ExternalResultCache, root: Path) -> None:
    """文書のブランチの結果を捨てる。"""
    cache.discard_branch("ext", "develop")


def _discard_other_branch(cache: ExternalResultCache, root: Path) -> None:
    """文書と違うブランチの結果を捨てる。"""
    cache.discard_branch("ext", "main")


def _discard_all(cache: ExternalResultCache, root: Path) -> None:
    """全ての結果を捨てる。"""
    cache.clear()


@pytest.mark.parametrize(
    ("discard", "expected"),
    [
        pytest.param(_discard_ref, None, id="discard"),
        pytest.param(_discard_branch, None, id="discard_branch"),
        pytest.param(_discard_all, None, id="clear"),
        pytest.param(_discard_other_branch, _ok(), id="other_branch"),
    ],
)
def test_external_result_cache_when_discarded_during_fetch(
    tmp_path: Path,
    discard: Callable[[ExternalResultCache, Path], None],
    expected: ExternalResult | None,
) -> None:
    """取得の間に捨てられた結果は保持しない（正常系）。"""
    # 準備
    cache = ExternalResultCache()
    generation = cache.generation(EXT_A)
    # 実行
    discard(cache, tmp_path)
    cache.put(tmp_path, EXT_A, _ok(), generation=generation)
    # 検証
    assert cache.get(tmp_path, EXT_A) == expected


@pytest.mark.parametrize(
    ("result", "discard", "expected_calls"),
    [
        pytest.param(_ok(), _discard_nothing, 1, id="ok"),
        pytest.param(_unreachable(), _discard_nothing, 2, id="unreachable"),
        pytest.param(_missing(), _discard_nothing, 2, id="missing"),
        pytest.param(_ok(), _discard_ref, 2, id="ok_discard"),
        pytest.param(_ok(), _discard_branch, 2, id="ok_discard_branch"),
        pytest.param(_ok(), _discard_all, 2, id="ok_clear"),
    ],
)
def test_external_result_cache_check(
    tmp_path: Path,
    result: ExternalResult,
    discard: Callable[[ExternalResultCache, Path], None],
    expected_calls: int,
) -> None:
    """ok だけを保持し、捨てると確認し直す（正常系）。"""
    # 準備
    cache = ExternalResultCache()
    calls: list[int] = []

    def _run() -> ExternalResult:
        """呼ばれた回数を数えて、決めた結果を返却する。"""
        calls.append(1)
        return result

    # 実行
    first = cache.check(tmp_path, EXT_A, _run)
    discard(cache, tmp_path)
    second = cache.check(tmp_path, EXT_A, _run)
    # 検証
    assert (first, second) == (result, result)
    assert len(calls) == expected_calls


class _GatedRun:
    """1 回目だけ合図が来るまで止まり、呼ばれた順の理由を持つ結果を返却する確認。"""

    def __init__(self) -> None:
        """止まったことと、進めてよいことの合図を作る。"""
        self.entered = threading.Event()
        self.release = threading.Event()
        self.count = 0

    def __call__(self) -> ExternalResult:
        """呼ばれた回数を数え、合図を待って結果を返却する。"""
        self.count += 1
        order = self.count
        self.entered.set()
        self.release.wait(WAIT_TIMEOUT_SEC)
        return _ok(uncommittable=f"{order} 回目")


def _overlapping_checks(cache: ExternalResultCache, root: Path, run: _GatedRun) -> list[str | None]:
    """5 つのスレッドから重ねて確認し、それぞれの理由を返却する。"""
    with ThreadPoolExecutor(max_workers=5) as pool:
        first = pool.submit(cache.check, root, EXT_A, run)
        assert run.entered.wait(WAIT_TIMEOUT_SEC)
        others = [pool.submit(cache.check, root, EXT_A, run) for _ in range(4)]
        # 重ねた確認が待ち始めるまで置いてから進める
        time.sleep(OVERLAP_WAIT_SEC)
        run.release.set()
        return [future.result(WAIT_TIMEOUT_SEC).uncommittable for future in [first, *others]]


def _discarded_during_check(cache: ExternalResultCache, root: Path, run: _GatedRun) -> list[str | None]:
    """1 つ目の確認の間にブランチの結果を捨て、その後に 2 回確認して、それぞれの理由を返却する。"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(cache.check, root, EXT_A, run)
        assert run.entered.wait(WAIT_TIMEOUT_SEC)
        cache.discard_branch("ext", "develop")
        run.release.set()
        results = [first.result(WAIT_TIMEOUT_SEC)]
    results += [cache.check(root, EXT_A, run), cache.check(root, EXT_A, run)]
    return [result.uncommittable for result in results]


@pytest.mark.parametrize(
    ("check_all", "expected_calls", "expected"),
    [
        pytest.param(_overlapping_checks, 1, ["1 回目"] * 5, id="concurrent"),
        pytest.param(_discarded_during_check, 2, ["1 回目", "2 回目", "2 回目"], id="discarded"),
    ],
)
def test_external_result_cache_check_when_concurrent(
    tmp_path: Path,
    check_all: Callable[[ExternalResultCache, Path, _GatedRun], list[str | None]],
    expected_calls: int,
    expected: list[str],
) -> None:
    """重なった確認は 1 回にし、確認の間に捨てられたら後の要求で確認し直す（正常系）。"""
    # 準備
    run = _GatedRun()
    # 実行
    reasons = check_all(ExternalResultCache(), tmp_path, run)
    # 検証
    assert run.count == expected_calls
    assert reasons == expected


def test_external_watcher_start(
    make_watcher: MakeWatcher, tmp_path: Path
) -> None:
    """間隔ごとに見回り、stop で終わる（正常系）。"""
    # 準備
    calls: list[str] = []
    watcher, stop = make_watcher(
        targets=lambda: {("ext", "develop"): [tmp_path]},
        on_changed=lambda source, ref: None,
        heads=lambda source: calls.append(source) or {"develop": "a"},
        interval=0.01,
    )
    # 実行
    thread = watcher.start(stop)
    watched_twice = _wait_until(lambda: len(calls) >= 2)
    stop.set()
    thread.join(WAIT_TIMEOUT_SEC)
    # 検証
    assert watched_twice is True
    assert thread.daemon is True
    assert thread.is_alive() is False


def test_external_watcher_run_now(
    make_watcher: MakeWatcher,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
) -> None:
    """依頼したワークスペースの対象だけを見回る（正常系）。"""
    # 準備
    root = make_workspace(_external_item(make_item, "A-1"))
    heads = iter([{"develop": "a"}, {"develop": "b"}])
    requested: list[str] = []
    changed: list[tuple[str, str]] = []
    watcher, stop = make_watcher(
        targets=lambda: {},
        on_changed=lambda source, ref: changed.append((source, ref)),
        heads=lambda source: requested.append(source) or next(heads),
        interval=LONG_INTERVAL_SEC,
    )
    # 最初に確認した値（a）を記録し、その通知を数えから除外する
    watcher.watch_once([("ext", "develop")])
    changed.clear()
    watcher.start(stop)
    # 実行
    watcher.run_now(root)
    # 検証
    assert changed == [("ext", "develop")]
    assert requested == ["ext", "ext"]


def test_external_watcher_run_now_when_no_external(
    make_watcher: MakeWatcher,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
) -> None:
    """外部の資料が無ければ依頼しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    requested: list[str] = []
    watcher, _stop = make_watcher(
        targets=lambda: {},
        on_changed=lambda source, ref: None,
        heads=lambda source: requested.append(source) or {},
        interval=LONG_INTERVAL_SEC,
    )
    # 実行（見回りを始めていないので、依頼すれば返らない）
    watcher.run_now(root)
    # 検証
    assert requested == []


def test_external_watcher_watch_once(
    make_watcher: MakeWatcher,
) -> None:
    """最初に確認したブランチと、変わったブランチだけを通知する（正常系）。"""
    # 準備
    heads = iter([{"develop": "a", "main": "m"}, {"develop": "b", "main": "m"}, {"main": "m"}])
    requested: list[str] = []
    changed: list[tuple[str, str]] = []
    watcher, _stop = make_watcher(
        targets=lambda: {},
        on_changed=lambda source, ref: changed.append((source, ref)),
        heads=lambda source: requested.append(source) or next(heads),
        interval=LONG_INTERVAL_SEC,
    )
    branches = [("ext", "develop"), ("ext", "main")]
    # 実行
    first = watcher.watch_once(branches)
    second = watcher.watch_once(branches)
    third = watcher.watch_once(branches)
    # 検証
    assert first == [("ext", "develop"), ("ext", "main")]
    assert second == [("ext", "develop")]
    assert third == [("ext", "develop")]
    assert changed == [("ext", "develop"), ("ext", "main"), ("ext", "develop"), ("ext", "develop")]
    assert requested == ["ext", "ext", "ext"]


def test_external_watcher_watch_once_when_unreachable(
    make_watcher: MakeWatcher,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """届かない間は飛ばし、変わり目だけ記録する（正常系）。"""
    # 準備
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    replies: list[dict[str, str] | ProjectIndexError] = [
        {"develop": "a"},
        ProjectIndexError(None, "つながりません"),
        ProjectIndexError(None, "つながりません"),
        {"develop": "b"},
    ]

    def _heads(source: str) -> dict[str, str]:
        """並びの順に、先頭の commit を返却するか ProjectIndexError を送出する。"""
        reply = replies.pop(0)
        if isinstance(reply, ProjectIndexError):
            raise reply
        return reply

    changed: list[tuple[str, str]] = []
    watcher, _stop = make_watcher(
        targets=lambda: {},
        on_changed=lambda source, ref: changed.append((source, ref)),
        heads=_heads,
        interval=LONG_INTERVAL_SEC,
    )
    branches = [("ext", "develop")]
    # 実行
    first = watcher.watch_once(branches)
    second = watcher.watch_once(branches)
    third = watcher.watch_once(branches)
    last_while_unreachable = watcher._last[("ext", "develop")]
    fourth = watcher.watch_once(branches)
    # 検証
    assert (first, second, third, fourth) == ([("ext", "develop")], [], [], [("ext", "develop")])
    assert last_while_unreachable == "a"
    assert changed == [("ext", "develop"), ("ext", "develop")]
    events = [(record.levelno, record.getMessage()) for record in caplog.records if record.name == LOGGER_NAME]
    assert events == [
        (logging.WARNING, "mindstella.external.unreachable"),
        (logging.INFO, "mindstella.external.reachable"),
    ]


@pytest.mark.parametrize(
    ("path", "listed", "body", "checked", "expected_uncommittable", "expected_marked_in", "expected_format"),
    [
        pytest.param("docs/a.md", {"path": "docs/a.md"}, "x", None, None, None, "markdown", id="committable"),
        pytest.param(
            "docs/a.md",
            {"path": "docs/a.md"},
            "x",
            BRANCH_NOT_ALLOWED,
            BRANCH_NOT_ALLOWED,
            None,
            "markdown",
            id="uncommittable",
        ),
        pytest.param(
            "docs/a.html", {"path": "docs/a.html"}, "<p>x</p>", None, None, 'data-line="1"', "html", id="html"
        ),
        # 管理用の YAML で配信する文書: 一覧の path は YAML を指し、本文のパスは bodyPath にある
        pytest.param(
            "docs/a.md",
            {"path": "docs/files.yml", "bodyPath": "docs/a.md"},
            "x",
            None,
            None,
            None,
            "markdown",
            id="body_path",
        ),
    ],
)
def test_fetch_external(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    path: str,
    listed: dict[str, str],
    body: str,
    checked: str | None,
    expected_uncommittable: str | None,
    expected_marked_in: str | None,
    expected_format: str,
) -> None:
    """本文と ID・バージョン・直コミットの可否を返却する（正常系）。"""
    # 準備
    checks: list[dict[str, object]] = []
    monkeypatch.setattr(
        project_index, "get_doc", ignoring_args(lambda: {"id": "D1", "body": body})
    )
    monkeypatch.setattr(
        project_index,
        "list_docs",
        ignoring_args(lambda: [{**listed, "id": "D1", "version": "v1", "name": "台本 1"}]),
    )

    def _check(port: int, source: str, cwd: Path, **kwargs: object) -> str | None:
        checks.append(kwargs)
        return checked

    monkeypatch.setattr(project_index, "check_direct_commit", _check)
    # 実行
    result = external_docs.fetch_external(
        ExternalRef(source="ext", ref="develop", path=path), port=PI_PORT, cwd=tmp_path
    )
    # 検証
    assert (result.status, result.body, result.doc_id, result.version) == ("ok", body, "D1", "v1")
    assert result.name == "台本 1"
    assert result.body_format == expected_format
    assert result.uncommittable == expected_uncommittable
    assert (result.marked_body is None) == (expected_marked_in is None)
    assert expected_marked_in is None or expected_marked_in in (result.marked_body or "")
    assert checks == [{"ref": "develop", "doc_id": "D1", "version": "v1", "body": body}]


def test_fetch_external_when_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """404 は missing にする（正常系）。"""
    # 準備
    listed: list[str] = []

    def _get_doc(port: int, source: str, path: str, *, ref: str) -> dict[str, object]:
        raise DocMissingError(missing="ref", value="feature")

    monkeypatch.setattr(project_index, "get_doc", _get_doc)

    def _list_docs(port: int, source: str, *, ref: str | None = None) -> list[dict[str, object]]:
        listed.append(source)
        return []

    monkeypatch.setattr(project_index, "list_docs", _list_docs)
    # 実行
    result = external_docs.fetch_external(EXT_A, port=PI_PORT, cwd=tmp_path)
    # 検証
    assert (result.status, result.missing, result.body) == ("missing", "ref", None)
    assert listed == []


def _raise_unreachable(*args: object, **kwargs: object) -> object:
    """project-index へつながらない ProjectIndexError を送出する。"""
    raise ProjectIndexError(None, "つながりません")


@pytest.mark.parametrize(
    "failing",
    [
        pytest.param("get_doc", id="get_doc"),
        pytest.param("list_docs", id="list_docs"),
        pytest.param("check_direct_commit", id="check_direct_commit"),
    ],
)
def test_fetch_external_when_unreachable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failing: str
) -> None:
    """届かなければ unreachable にする（正常系）。"""
    # 準備
    monkeypatch.setattr(project_index, "get_doc", ignoring_args(lambda: {"id": "D1", "body": "x"}))
    monkeypatch.setattr(
        project_index,
        "list_docs",
        ignoring_args(lambda: [{"path": "docs/a.md", "id": "D1", "version": "v1", "name": "台本 1"}]),
    )
    monkeypatch.setattr(project_index, "check_direct_commit", ignoring_args(lambda: None))
    monkeypatch.setattr(project_index, failing, _raise_unreachable)
    # 実行
    result = external_docs.fetch_external(EXT_A, port=PI_PORT, cwd=tmp_path)
    # 検証
    assert result.status == "unreachable"
    assert "つながりません" in (result.error or "")


def _set_converted_doc(
    monkeypatch: pytest.MonkeyPatch, content: str | None, checks: list[dict[str, object]]
) -> None:
    """p.yaml を変換で表示する文書として返す get_doc・list_docs と、呼ばれた引数を記録する check_direct_commit を差し替える。"""

    def _get_doc(port: int, source: str, doc_path: str, *, ref: str) -> dict[str, object]:
        return {"id": "D1", "body": None, "markdown": "# x", "content": content}

    def _list_docs(port: int, source: str, *, ref: str | None = None) -> list[dict[str, object]]:
        return [{"path": "p.yaml", "id": "D1", "version": "v1", "name": "プロンプト 1"}]

    monkeypatch.setattr(project_index, "get_doc", _get_doc)
    monkeypatch.setattr(project_index, "list_docs", _list_docs)

    def _check(port: int, source: str, cwd: Path, **kwargs: object) -> str | None:
        checks.append(kwargs)
        return None

    monkeypatch.setattr(project_index, "check_direct_commit", _check)


def test_fetch_external_when_converted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """変換の結果を本文にし、content の置き換えで可否を確認する（正常系）。"""
    # 準備
    checks: list[dict[str, object]] = []
    _set_converted_doc(monkeypatch, "id: D1", checks)
    # 実行
    result = external_docs.fetch_external(
        ExternalRef(source="ext", ref="develop", path="p.yaml"), port=PI_PORT, cwd=tmp_path
    )
    # 検証
    assert (result.status, result.body_format, result.body) == ("ok", "converted", "# x")
    assert (result.marked_body, result.uncommittable) == (None, None)
    assert checks == [{"ref": "develop", "doc_id": "D1", "version": "v1", "content": "id: D1"}]


def test_fetch_external_when_converted_without_content(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """content を持たない変換の文書は確認せずに直コミットできないとする（正常系）。"""
    # 準備
    checks: list[dict[str, object]] = []
    _set_converted_doc(monkeypatch, None, checks)
    # 実行
    result = external_docs.fetch_external(
        ExternalRef(source="ext", ref="develop", path="p.yaml"), port=PI_PORT, cwd=tmp_path
    )
    # 検証
    assert (result.status, result.body_format) == ("ok", "converted")
    assert result.uncommittable == "変換で表示する文書のうち、1 ファイル 1 文書の YAML でない文書は直コミットできません"
    assert result.uncommittable == external_docs.CONVERTED_UNCOMMITTABLE
    assert checks == []


@pytest.mark.parametrize(
    ("doc", "expected_conversion_error", "expected_error"),
    [
        pytest.param(
            {
                "id": "D1",
                "body": None,
                "markdown": None,
                "conversionError": {"reason": "exit", "kind": "k", "detail": "exit 1"},
            },
            "exit 1",
            "本文を持たない文書です: docs/a.md\n変換に失敗しました: exit 1",
            id="conversion_error",
        ),
        pytest.param(
            {
                "id": "D1",
                "body": None,
                "markdown": None,
                "conversionError": {
                    "reason": "exit",
                    "kind": "k",
                    "detail": "exit 1",
                    "file": "p.yaml",
                    "line": 3,
                    "column": 5,
                },
            },
            "p.yaml:3:5: exit 1",
            "本文を持たない文書です: docs/a.md\n変換に失敗しました: p.yaml:3:5: exit 1",
            id="conversion_error_with_position",
        ),
        pytest.param(
            {"id": "D1", "body": None, "markdown": None},
            None,
            "本文を持たない文書です: docs/a.md",
            id="no_conversion_error",
        ),
        pytest.param(
            {"id": "D1", "body": None, "markdown": None, "conversionError": "x"},
            None,
            "本文を持たない文書です: docs/a.md",
            id="conversion_error_not_object",
        ),
    ],
)
def test_fetch_external_when_no_body(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    doc: dict[str, object],
    expected_conversion_error: str | None,
    expected_error: str,
) -> None:
    """本文も変換の結果も持たなければ no_body にする（正常系）。"""
    # 準備
    calls: list[str] = []

    def _get_doc(port: int, source: str, doc_path: str, *, ref: str) -> dict[str, object]:
        return doc

    def _list_docs(port: int, source: str, *, ref: str | None = None) -> list[dict[str, object]]:
        calls.append("list_docs")
        return []

    def _check(*args: object, **kwargs: object) -> str | None:
        calls.append("check")
        return None

    monkeypatch.setattr(project_index, "get_doc", _get_doc)
    monkeypatch.setattr(project_index, "list_docs", _list_docs)
    monkeypatch.setattr(project_index, "check_direct_commit", _check)
    # 実行
    result = external_docs.fetch_external(EXT_A, port=PI_PORT, cwd=tmp_path)
    # 検証
    assert (result.status, result.body, result.body_format) == ("no_body", None, None)
    assert result.conversion_error == expected_conversion_error
    assert result.error == expected_error
    assert calls == []


def _doc_reply(doc: dict[str, object]) -> Callable[..., dict[str, object]]:
    """決めた文書を返却する get_doc を作る。"""
    return ignoring_args(lambda: {"id": "D1", **doc})


def _raise_missing_doc(*args: object, **kwargs: object) -> dict[str, object]:
    """文書が無いとして DocMissingError を送出する。"""
    raise DocMissingError(missing="doc", value="docs/a.md")


@pytest.mark.parametrize(
    ("path", "get_doc", "expected", "has_marked"),
    [
        pytest.param("docs/a.md", _doc_reply({"body": "x"}), ("ok", "markdown", "x"), False, id="markdown"),
        pytest.param("a.html", _doc_reply({"body": "<p>x</p>"}), ("ok", "html", "<p>x</p>"), True, id="html"),
        pytest.param(
            "p.yaml", _doc_reply({"body": None, "markdown": "# x"}), ("ok", "converted", "# x"), False, id="converted"
        ),
        pytest.param(
            "p.yaml", _doc_reply({"body": None, "markdown": None}), ("no_body", None, None), False, id="no_body"
        ),
        pytest.param("docs/a.md", _raise_missing_doc, ("missing", None, None), False, id="missing"),
        pytest.param("docs/a.md", _raise_unreachable, ("unreachable", None, None), False, id="unreachable"),
    ],
)
def test_fetch_external_body(
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    get_doc: Callable[..., object],
    expected: tuple[str, str | None, str | None],
    *,
    has_marked: bool,
) -> None:
    """文書の取得だけで本文を返却する（正常系）。"""
    # 準備
    called: list[str] = []
    monkeypatch.setattr(project_index, "get_doc", get_doc)
    monkeypatch.setattr(project_index, "list_docs", ignoring_args(lambda: called.append("list_docs")))
    monkeypatch.setattr(project_index, "check_direct_commit", ignoring_args(lambda: called.append("check")))
    # 実行
    result = external_docs.fetch_external_body(ExternalRef(source="ext", ref="develop", path=path), port=PI_PORT)
    # 検証
    assert (result.status, result.body_format, result.body) == expected
    assert (result.marked_body is not None) is has_marked
    assert (result.doc_id, result.version, result.name, result.uncommittable) == (None, None, None, None)
    assert called == []


def test_check_external_commit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """1 回だけ確認し、本文の保持とは分ける（正常系）。"""
    # 準備
    cache = ExternalResultCache()
    cache.put(tmp_path, EXT_A, _ok(body="保持した本文"), generation=cache.generation(EXT_A))
    calls: list[ExternalRef] = []
    monkeypatch.setattr(
        external_docs, "fetch_external", _recording_fetch(calls, lambda ref: _ok(uncommittable="r"))
    )
    # 実行
    first = external_docs.check_external_commit(EXT_A, port=PI_PORT, cwd=tmp_path, cache=cache)
    second = external_docs.check_external_commit(EXT_A, port=PI_PORT, cwd=tmp_path, cache=cache)
    # 検証
    assert (first.uncommittable, second.uncommittable) == ("r", "r")
    assert calls == [EXT_A]


def test_resolve_external_docs(make_item: MakeItem, tmp_path: Path) -> None:
    """保持した結果を使い回し、無いものだけ取得する（正常系）。"""
    # 準備
    items = [
        _external_item(make_item, "A-1", path="docs/a.md"),
        _external_item(make_item, "A-2", path="docs/b.md"),
        make_item("A-3"),
    ]
    ext_b = ExternalRef(source="ext", ref="develop", path="docs/b.md")
    cache = ExternalResultCache()
    cache.put(tmp_path, EXT_A, _ok(body="保持した本文"), generation=cache.generation(EXT_A))
    calls: list[ExternalRef] = []
    fetch = _recording_fetch(calls, lambda ref: _ok(body="取得した本文"))
    # 実行
    records, cacheable = external_docs.resolve_external_docs(
        [store.as_item(item, "docs") for item in items], port=PI_PORT, cwd=tmp_path, cache=cache, fetch=fetch
    )
    # 検証
    assert sorted(records) == ["A-1", "A-2"]
    assert records["A-1"]["body"] == "保持した本文"
    assert records["A-2"]["body"] == "取得した本文"
    assert calls == [ext_b]
    assert cacheable is True
    held = cache.get(tmp_path, ext_b)
    assert held is not None
    assert held.body == "取得した本文"


def test_resolve_external_docs_when_unreachable(make_item: MakeItem, tmp_path: Path) -> None:
    """届かない配信元の残りは呼ばずに unreachable にする（正常系）。"""
    # 準備
    items = [
        _external_item(make_item, "A-1", path="docs/a.md"),
        _external_item(make_item, "A-2", path="docs/b.md"),
        _external_item(make_item, "A-3", source="other", path="docs/c.md"),
    ]
    cache = ExternalResultCache()
    calls: list[ExternalRef] = []
    fetch = _recording_fetch(calls, lambda ref: _unreachable() if ref.source == "ext" else _ok())
    # 実行
    records, cacheable = external_docs.resolve_external_docs(
        [store.as_item(item, "docs") for item in items], port=PI_PORT, cwd=tmp_path, cache=cache, fetch=fetch
    )
    # 検証
    assert [records[item_id]["status"] for item_id in ("A-1", "A-2", "A-3")] == [
        "unreachable",
        "unreachable",
        "ok",
    ]
    assert calls == [EXT_A, ExternalRef(source="other", ref="develop", path="docs/c.md")]
    assert cacheable is False
    assert cache.get(tmp_path, EXT_A) is None


def _hold_body(cache: ExternalResultCache, root: Path) -> None:
    """本文を保持しておく。"""
    cache.put(root, EXT_A, _ok(body="保持した本文"), generation=cache.generation(EXT_A))


def _hold_nothing(cache: ExternalResultCache, root: Path) -> None:
    """何も保持しない。"""


@pytest.mark.parametrize(
    ("prepare", "fetched", "expected_body", "expected_calls", "expected_held_body"),
    [
        pytest.param(
            _hold_body,
            _ok(body="取得した本文"),
            "保持した本文",
            0,
            "保持した本文",
            id="held",
        ),
        pytest.param(_hold_nothing, _ok(body="取得した本文"), "取得した本文", 1, "取得した本文", id="fetched"),
        pytest.param(_hold_nothing, _missing(), None, 1, None, id="missing"),
    ],
)
def test_external_body(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    prepare: Callable[[ExternalResultCache, Path], None],
    fetched: ExternalResult,
    expected_body: str | None,
    expected_calls: int,
    expected_held_body: str | None,
) -> None:
    """保持した本文を返し、無ければ取得する（正常系）。"""
    # 準備
    cache = ExternalResultCache()
    # 保持済みの場合は結果を入れておく
    prepare(cache, tmp_path)
    calls: list[ExternalRef] = []
    monkeypatch.setattr(external_docs, "fetch_external_body", _recording_fetch(calls, lambda ref: fetched))
    # 実行
    body = external_docs.external_body(EXT_A, port=PI_PORT, cwd=tmp_path, cache=cache)
    # 検証
    assert body == expected_body
    assert len(calls) == expected_calls
    assert getattr(cache.get(tmp_path, EXT_A), "body", None) == expected_held_body


@pytest.mark.parametrize(
    ("fetched", "expected"),
    [
        pytest.param(
            _ok(body="x", uncommittable=None, body_format="markdown"),
            {
                "doc_id": "D1",
                "version": "v1",
                "body": "x",
                "body_format": "markdown",
                "uncommittable": None,
                "error": None,
            },
            id="ok",
        ),
        pytest.param(
            _unreachable("r"),
            {"doc_id": None, "version": None, "body": None, "body_format": None, "uncommittable": None, "error": "r"},
            id="unreachable",
        ),
        pytest.param(
            _no_body(error="e"),
            {"doc_id": None, "version": None, "body": None, "body_format": None, "uncommittable": None, "error": "e"},
            id="no_body",
        ),
    ],
)
def test_external_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fetched: ExternalResult, expected: dict[str, object]
) -> None:
    """取得できた値と、取得できなかった理由を返却する（正常系）。"""
    # 準備
    calls: list[ExternalRef] = []
    monkeypatch.setattr(external_docs, "fetch_external", _recording_fetch(calls, lambda ref: fetched))
    # 実行
    target = external_docs.external_target(EXT_A, port=PI_PORT, cwd=tmp_path)
    # 検証
    assert target == {"source": "ext", "ref": "develop", "path": "docs/a.md", **expected}
    assert calls == [EXT_A]


def test_check_external(make_item: MakeItem, tmp_path: Path) -> None:
    """結果ごとに問題と警告に分ける（正常系）。"""
    # 準備
    items = [
        _external_item(make_item, "A-1", path="docs/a.md"),
        _external_item(make_item, "A-2", path="docs/b.md"),
        _external_item(make_item, "A-3", path="docs/c.md"),
        _external_item(make_item, "A-4", source="other", path="docs/d.md"),
        _external_item(make_item, "A-5", path="docs/e.yaml"),
    ]
    results = {
        "docs/a.md": _ok(),
        "docs/b.md": _missing("doc"),
        "docs/c.md": _ok(uncommittable=BRANCH_NOT_ALLOWED),
        "docs/d.md": _unreachable(),
        "docs/e.yaml": _no_body(conversion_error="e"),
    }
    calls: list[ExternalRef] = []
    fetch = _recording_fetch(calls, lambda ref: results[ref.path])
    # 実行
    problems, warnings = external_docs.check_external(
        [store.as_item(item, "docs") for item in items], port=PI_PORT, cwd=tmp_path, fetch=fetch
    )
    # 検証
    assert [(problem.kind, problem.file, problem.id, problem.key) for problem in problems] == [
        ("missing_external", ".mindstella/docs.yaml", "A-2", "items[1].external")
    ]
    assert [(warning["kind"], warning["key"]) for warning in warnings] == [
        ("uncommittable_external", "items[2].external"),
        ("external_unchecked", "items[3].external"),
        ("external_without_body", "items[4].external"),
    ]
    without_body = warnings[2]["detail"]
    assert ("A-5" in without_body, "e" in without_body) == (True, True)


def test_register_external_doc(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """行を追加して ID と可否を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    history_before = _read_bytes(root / RECORD_DIR / "history.yaml")
    changes_before = _read_bytes(root / RECORD_DIR / "changes.yaml")
    calls: list[ExternalRef] = []
    fetch = _recording_fetch(calls, lambda ref: _ok(name="台本 1", uncommittable=None))
    locks: list[int] = []
    # 実行
    result = external_docs.register_external_doc(
        root,
        source="ext",
        ref="develop",
        path="docs/a.md",
        port=PI_PORT,
        lock=_counting_lock(locks),
        fetch=fetch,
    )
    # 検証
    assert result == {
        "id": "A-2",
        "registered": True,
        "doc_id": "D1",
        "committable": True,
        "uncommittable": None,
    }
    assert _read_docs(root)[1] == {
        "id": "A-2",
        "title": "台本 1",
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": "ext", "ref": "develop", "path": "docs/a.md"},
    }
    assert calls == [EXT_A]
    assert locks == [1]
    assert _read_bytes(root / RECORD_DIR / "history.yaml") == history_before
    assert _read_bytes(root / RECORD_DIR / "changes.yaml") == changes_before


def test_register_external_doc_when_registered(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """登録済みなら書き込まない（正常系）。"""
    # 準備
    root = make_workspace(_external_item(make_item, "A-1"))
    before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    fetch = _recording_fetch([], lambda ref: _ok(name="台本 1"))
    # 実行
    result = external_docs.register_external_doc(
        root,
        source="ext",
        ref="develop",
        path="docs/a.md",
        port=PI_PORT,
        lock=_counting_lock([]),
        fetch=fetch,
    )
    # 検証
    assert (result["id"], result["registered"]) == ("A-1", False)
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == before


@pytest.mark.parametrize(
    ("source", "path", "expected_argument"),
    [
        pytest.param("ext", "../a.md", "path", id="parent"),
        pytest.param("ext", "/a.md", "path", id="absolute"),
        pytest.param("ext", "", "path", id="empty"),
        pytest.param(None, "docs/a.md", "source", id="own_workspace"),
    ],
)
def test_register_external_doc_when_invalid_argument(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    source: str | None,
    path: str,
    expected_argument: str,
) -> None:
    """合わない引数は断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    # None はワークスペース自身の配信元の ID
    given_source = source or workspace_id_of(root)
    calls: list[ExternalRef] = []
    fetch = _recording_fetch(calls, lambda ref: _ok(name="台本 1"))
    # 実行・検証
    with pytest.raises(ArgumentError) as raised:
        external_docs.register_external_doc(
            root,
            source=given_source,
            ref="develop",
            path=path,
            port=PI_PORT,
            lock=_counting_lock([]),
            fetch=fetch,
        )
    assert raised.value.argument == expected_argument
    assert calls == []


def test_register_external_doc_when_not_found(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """missing は ExternalDocNotFoundError（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    fetch = _recording_fetch([], lambda ref: _missing("ref"))
    # 実行・検証
    with pytest.raises(ExternalDocNotFoundError, match="ブランチがありません: feature"):
        external_docs.register_external_doc(
            root,
            source="ext",
            ref="feature",
            path="docs/a.md",
            port=PI_PORT,
            lock=_counting_lock([]),
            fetch=fetch,
        )
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == before


def test_register_external_doc_when_unreachable(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """unreachable は ProjectIndexUnavailableError（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    fetch = _recording_fetch([], lambda ref: _unreachable())
    locks: list[int] = []
    # 実行・検証
    with pytest.raises(ProjectIndexUnavailableError, match="つながりません"):
        external_docs.register_external_doc(
            root,
            source="ext",
            ref="develop",
            path="docs/a.md",
            port=PI_PORT,
            lock=_counting_lock(locks),
            fetch=fetch,
        )
    assert locks == []


@pytest.mark.parametrize(
    ("conversion_error", "expected_message"),
    [
        pytest.param("exit 1", "本文を持たない文書です: docs/a.md\n変換に失敗しました: exit 1", id="conversion_error"),
        pytest.param(None, "本文を持たない文書です: docs/a.md", id="no_conversion_error"),
    ],
)
def test_register_external_doc_when_without_body(
    make_workspace: MakeWorkspace, make_item: MakeItem, conversion_error: str | None, expected_message: str
) -> None:
    """本文も変換の結果も持たない文書は断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    fetch = _recording_fetch([], lambda ref: _no_body(conversion_error=conversion_error))
    locks: list[int] = []
    # 実行・検証
    with pytest.raises(ExternalDocWithoutBodyError) as raised:
        external_docs.register_external_doc(
            root,
            source="ext",
            ref="develop",
            path="docs/a.md",
            port=PI_PORT,
            lock=_counting_lock(locks),
            fetch=fetch,
        )
    assert str(raised.value) == expected_message
    assert (raised.value.path, raised.value.conversion_error) == ("docs/a.md", conversion_error)
    assert locks == []


def test_register_external_doc_when_converted(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """変換で表示する文書も登録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    fetch = _recording_fetch(
        [], lambda ref: _ok(body="# x", body_format="converted", name="プロンプト 1", uncommittable=None)
    )
    # 実行
    result = external_docs.register_external_doc(
        root,
        source="ext",
        ref="develop",
        path="content/prompts/p1.yaml",
        port=PI_PORT,
        lock=_counting_lock([]),
        fetch=fetch,
    )
    # 検証
    assert (result["registered"], result["committable"]) == (True, True)
    assert _read_docs(root)[1] == {
        "id": "A-2",
        "title": "プロンプト 1",
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": "ext", "ref": "develop", "path": "content/prompts/p1.yaml"},
    }


def _write_favorites(root: Path, *item_ids: str) -> None:
    """favorites.yaml に ID の行を書き込む。"""
    write_yaml(
        root / RECORD_DIR / "favorites.yaml",
        {"items": [{"id": item_id, "added": "2026-12-01T00:00:00+00:00"} for item_id in item_ids]},
    )


def test_unregister_external_doc(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """資料とお気に入りの行を削除する（正常系）。"""
    # 準備
    root = make_workspace(
        _external_item(make_item, "A-1"), make_item("A-2"), bodies={"A-2.mark.md": "本文\n"}
    )
    _write_favorites(root, "A-1")
    # 実行
    result = external_docs.unregister_external_doc(root, item_id="A-1", find_referrers=wiring.find_referrers, remove_favorite=wiring.remove_favorite)
    # 検証
    assert result == {"id": "A-1", "unfavorited": True}
    assert [item["id"] for item in _read_docs(root)] == ["A-2"]
    favorites = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "favorites.yaml").read_text(encoding="utf-8"))))
    assert favorites["items"] == []


def test_unregister_external_doc_when_not_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """本文の資料は断る（異常系）。"""
    # 準備
    root = make_workspace(
        _external_item(make_item, "A-1"), make_item("A-2"), bodies={"A-2.mark.md": "本文\n"}
    )
    _write_favorites(root, "A-1")
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(NotExternalDocError, match="A-2"):
        external_docs.unregister_external_doc(root, item_id="A-2", find_referrers=wiring.find_referrers, remove_favorite=wiring.remove_favorite)
    assert snapshot_tree(root) == before


def test_unregister_external_doc_when_referenced(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """指されている資料は断る（異常系）。"""
    # 準備
    root = make_workspace(
        _external_item(make_item, "A-1"), make_item("D-1", related=[{"to": "A-1", "type": "see_also"}])
    )
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(ItemReferencedError) as raised:
        external_docs.unregister_external_doc(root, item_id="A-1", find_referrers=wiring.find_referrers, remove_favorite=wiring.remove_favorite)
    assert "D-1" in "\n".join([str(raised.value), *raised.value.lines])
    assert snapshot_tree(root) == before


def test_unregister_external_doc_when_favorites_write_failed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
) -> None:
    """お気に入りを書き込めなければ資料の行も戻す（異常系）。"""
    # 準備
    root = make_workspace(
        _external_item(make_item, "A-1"), make_item("A-2"), bodies={"A-2.mark.md": "本文\n"}
    )
    _write_favorites(root, "A-1")
    before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    monkeypatch.setattr("os.replace", failing_replace("favorites.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        external_docs.unregister_external_doc(root, item_id="A-1", find_referrers=wiring.find_referrers, remove_favorite=wiring.remove_favorite)
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == before


@pytest.mark.parametrize(
    ("value", "expected"),
    [pytest.param("0.5", 0.5, id="environ"), pytest.param("", 7.0, id="default")],
)
def test_watch_interval(monkeypatch: pytest.MonkeyPatch, value: str, expected: float) -> None:
    """環境変数があればその値、無ければ既定値にする（正常系）。"""
    # 準備
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_EXTERNAL_WATCH_INTERVAL": 7.0})
    monkeypatch.setenv("MINDSTELLA_EXTERNAL_WATCH_INTERVAL", value)
    # 実行
    result = external_docs.watch_interval()
    # 検証
    assert result == expected
