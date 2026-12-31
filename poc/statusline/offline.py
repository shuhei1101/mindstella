"""Claude Code を起動せずに確認できる条件（出力・終了コード・所要時間・取り消し・記録の失敗）を測る（PoC）。"""

import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
RELAY = [sys.executable, str(HERE / "relay.py")]
USER = "python3 ~/.claude/statusline.py"
RAW = Path(sys.argv[1]).read_bytes()


def run(args, **kw):
    begin = time.perf_counter()
    done = subprocess.run(args, input=RAW, capture_output=True, check=False, **kw)
    return done, (time.perf_counter() - begin) * 1000


def measure(label, record):
    direct = [run(USER, shell=True)[1] for _ in range(20)]
    relayed = [run([*RELAY, record, USER])[1] for _ in range(20)]
    for name, values in (("直接", direct), ("中継", relayed)):
        print(f"{label} {name}: 最大 {max(values):.0f} ms・中央 {sorted(values)[10]:.0f} ms")


with tempfile.TemporaryDirectory() as folder:
    path = f"{folder}/record.json"
    direct, _ = run(USER, shell=True)
    relayed, _ = run([*RELAY, path, USER])
    print("標準出力の一致:", direct.stdout == relayed.stdout and len(direct.stdout) > 0, f"（{len(direct.stdout)} バイト）")
    print("終了コード 3 の中継:", run([*RELAY, path, "exit 3"])[0].returncode)
    broken, _ = run([*RELAY, "/proc/none/record.json", USER])
    print("記録の失敗時の標準出力の一致:", broken.stdout == direct.stdout, "終了コード", broken.returncode)
    measure("通常", path)

    # 取り消し: 実行の途中で終了させ、記録を毎回読み込む
    bad, killed = 0, 0
    for _ in range(200):
        process = subprocess.Popen([*RELAY, path, USER], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True)
        process.stdin.write(RAW)
        process.stdin.close()
        time.sleep(random.uniform(0, 0.08))
        if process.poll() is None:
            killed += 1
            os.killpg(process.pid, 9)
        process.wait()
        try:
            assert json.loads(Path(path).read_text())["model"]
        except Exception:
            bad += 1
    left = len(list(Path(folder).glob("*.tmp")))
    print(f"取り消し: 200 回中 {killed} 回を途中で終了、読み込めない記録 {bad} 件、残った一時ファイル {left} 件")

    workers = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(os.cpu_count())]
    try:
        measure("高負荷", path)
    finally:
        for worker in workers:
            worker.kill()
