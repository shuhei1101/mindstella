"""api_error_policy.py（API のエラーからの自動の再開の待ち時間・上限・再開の文）の単体テスト。"""

from __future__ import annotations

import pytest

from mindstella.features.sessions import api_error_policy
from mindstella.features.sessions.api_error_policy import ResumeLimits


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({}, ResumeLimits(initial_wait_sec=60.0, max_attempts=5), id="default"),
        pytest.param(
            {
                "MINDSTELLA_API_ERROR_RESUME_INITIAL_WAIT": "0.5",
                "MINDSTELLA_API_ERROR_RESUME_MAX_ATTEMPTS": "2",
            },
            ResumeLimits(initial_wait_sec=0.5, max_attempts=2),
            id="environ",
        ),
        pytest.param(
            {
                "MINDSTELLA_API_ERROR_RESUME_INITIAL_WAIT": "",
                "MINDSTELLA_API_ERROR_RESUME_MAX_ATTEMPTS": "",
            },
            ResumeLimits(initial_wait_sec=60.0, max_attempts=5),
            id="empty",
        ),
    ],
)
def test_resume_limits(environ: dict[str, str], expected: ResumeLimits) -> None:
    """環境変数が無ければ既定値にする（正常系）。"""
    # 実行
    result = api_error_policy.resume_limits(environ)
    # 検証
    assert result == expected


def test_resume_message() -> None:
    """マーカーで始まる 1 行の文を返却する（正常系）。"""
    # 実行
    result = api_error_policy.resume_message()
    # 検証
    assert result.startswith("[mindstella] 前の応答が、API のエラーで")
    assert "\n" not in result


@pytest.mark.parametrize(
    ("count", "jitter", "expected"),
    [
        pytest.param(0, 0.0, 10.0, id="first"),
        pytest.param(1, 0.0, 20.0, id="second"),
        pytest.param(3, 0.0, 80.0, id="fourth"),
        pytest.param(1, 0.1, 22.0, id="jitter"),
    ],
)
def test_resume_wait(count: int, jitter: float, expected: float) -> None:
    """再開の回数ごとに 2 倍にし、ジッターを加える（正常系）。"""
    # 実行
    result = api_error_policy.resume_wait(
        ResumeLimits(initial_wait_sec=10.0, max_attempts=5), count, jitter=jitter
    )
    # 検証
    assert result == pytest.approx(expected)
