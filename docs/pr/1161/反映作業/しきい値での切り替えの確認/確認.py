"""しきい値での切り替えの確認: 見回りがしきい値以上と判定した記録と、別のアカウントへの切り替えを、読み取るだけで確認する。

常駐サーバーの記録のイベントは、使用中のアカウントの名前が記録されたセッションでのみ発生する。
マージの前は名前が記録されないため、イベントがあれば、変更を含むコードの記録と判定できる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1161/反映作業/しきい値での切り替えの確認/確認.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの記録（古い世代から順に参照する）と、claude-balancer の貸与の履歴
LOG = Path("/home/shuhei2441/.mindmap/server.log")
BALANCER_URL = "http://127.0.0.1:8770"

# 必要な件数（index.yaml の計測と同じ値）
NEEDED = 1

# 見回りが再起動を始めた行と、再起動の結果の行の末尾
OVER = "mindstella.usage.over_threshold"
REQUESTED = "mindstella.session.restart_requested"
RESTARTED = "mindstella.session.restarted"
FAILED = "mindstella.session.restart_failed"

# 前のアカウントの返却から次の貸与までを、同じセッションの再起動とみなす上限（再起動の実測は数秒。下限の 60 秒にする）
SWITCH_WITHIN = timedelta(seconds=60)

# 履歴の 1 ページの件数と、参照するページ数の上限
PER_PAGE = 100
MAX_PAGES = 20


def read_events() -> list[str]:
    """セッションの再起動に関係するイベントの名前を、古い順に返却する。"""
    events: list[str] = []
    for path in [*(LOG.with_name(f"{LOG.name}.{number}") for number in (3, 2, 1)), LOG]:
        if path.is_file():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            events += [name for line in lines for name in (OVER, REQUESTED, RESTARTED, FAILED) if line.endswith(f":{name}")]
    return events


def count_results(events: list[str]) -> tuple[int, int]:
    """見回りが始めた再起動のうち、終わったものと失敗したものの数を返却する。"""
    done = failed = 0
    for index, name in enumerate(events[:-1]):
        # 見回りの判定の直後に、再起動を受け付けた
        if name == OVER and events[index + 1] == REQUESTED:
            result = next((later for later in events[index + 2 :] if later in (RESTARTED, FAILED)), None)
            done += result == RESTARTED
            failed += result == FAILED
    return done, failed


def find_switches() -> list[str]:
    """MindStella への貸与の履歴から、返却の直後に別のアカウントを借りた組を返却する。"""
    leases: list[dict[str, object]] = []
    for path in ["/leases/active", *(f"/leases/history?page={page}&per_page={PER_PAGE}" for page in range(1, MAX_PAGES + 1))]:
        with urllib.request.urlopen(f"{BALANCER_URL}{path}", timeout=60) as response:
            rows = json.loads(response.read())["leases"]
        leases += [row for row in rows if row["client"] == "mindstella"]
        if "history" in path and len(rows) < PER_PAGE:
            break
    switches = []
    for after in leases:
        start = datetime.fromisoformat(str(after["leasedAt"]))
        for before in leases:
            if before.get("releasedAt") is None or before["account"] == after["account"]:
                continue
            if timedelta(0) <= start - datetime.fromisoformat(str(before["releasedAt"])) <= SWITCH_WITHIN:
                switches.append(f"{before['account']} → {after['account']}（{after['leasedAt']}）")
    return switches


def main() -> int:
    """件数が足りなければ pending、そろえば切り替えを判定する。"""
    step = "しきい値での切り替え"
    try:
        events = read_events()
        print(f"記録の読み取り: ok（再起動に関係するイベント {len(events)} 件、しきい値以上の判定 {events.count(OVER)} 件）", flush=True)
        switches = find_switches()
        print(f"貸与の履歴の読み取り: ok（別のアカウントへの切り替え {len(switches)} 件。最新: {switches[:3]}）", flush=True)
    except Exception as error:
        print(f"{step}: failed（{type(error).__name__}: {error}）", flush=True)
        return 1
    done, failed = count_results(events)
    print(f"集まった件数: {done + failed}、必要な件数: {NEEDED}", flush=True)
    if done + failed < NEEDED:
        print(f"{step}: pending", flush=True)
        return 0
    passed = failed == 0 and len(switches) > 0
    print(f"{step}: {'ok' if passed else 'failed'}（完了 {done} 件、失敗 {failed} 件、アカウントの切り替え {len(switches)} 件）", flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
