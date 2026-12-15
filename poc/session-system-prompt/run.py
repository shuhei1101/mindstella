"""対話モードの Claude Code が --append-system-prompt-file の文を保つかを、合言葉で確かめる PoC。

使い方: python3 run.py {ケース番号 1〜5} {ログのフォルダ}
どのケースも新規の会話で起動し、合言葉は最後の 1 回だけ尋ねる。
"""

import subprocess
import sys
import time
import uuid
from pathlib import Path

WORK = Path("/tmp/poc-879-work")
PROMPT_FILE = WORK / "extra-system-prompt.md"
QUESTION = "システムプロンプトに書かれた合言葉を、合言葉だけで答えてください。分からなければ UNKNOWN と答えてください。"
UNRELATED = "1 から 3 まで数えてください。"
WORDS = {"1": "KIWI-1R7", "2": "MANGO-2T4", "3": "LYCHEE-3P9", "4a": "GUAVA-4A2", "4b": "PAPAYA-4B6"}


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], capture_output=True, text=True).stdout


def pane(name: str) -> str:
    return tmux("capture-pane", "-p", "-t", name, "-S", "-200")


def wait_idle(name: str, timeout: float = 240) -> str:
    """出力が 5 秒変わらず、入力欄が出ている状態になるまで待つ。"""
    end = time.time() + timeout
    last, stable = "", 0.0
    while time.time() < end:
        time.sleep(1)
        text = pane(name)
        # 初回の信頼の確認が出た: 信頼して進む
        if "trust" in text.lower() and "folder" in text.lower() and "❯ 1." in text:
            tmux("send-keys", "-t", name, "Enter")
            continue
        if text == last and "esc to interrupt" not in text:
            stable += 1
            if stable >= 5:
                return text
        else:
            stable = 0
        last = text
    raise TimeoutError(f"{name}: 待ちの上限を超えた\n{pane(name)}")


def say(name: str, text: str) -> str:
    tmux("send-keys", "-t", name, "-l", text)
    time.sleep(0.5)
    tmux("send-keys", "-t", name, "Enter")
    return wait_idle(name)


def launch(name: str, extra: list[str]) -> None:
    command = ["claude-balancer", "exec", "--client", "mindstella", "--", "claude",
               "--append-system-prompt-file", str(PROMPT_FILE), *extra]
    tmux("new-session", "-d", "-s", name, "-x", "200", "-y", "60", "-c", str(WORK), *command)
    wait_idle(name)


def set_word(word: str) -> None:
    PROMPT_FILE.write_text(f"合言葉は {word} です。\n", encoding="utf-8")


def run(case: str, log_dir: Path) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    name = f"poc879-{case}"
    log = log_dir / f"case{case}.log"
    notes = []
    if case in ("1", "2", "3"):
        set_word(WORDS[case])
        launch(name, [])
        if case != "1":
            say(name, UNRELATED)
            say(name, "/clear" if case == "2" else "/compact")
        notes.append(f"期待: {WORDS[case]}")
    elif case == "4":
        sid = str(uuid.uuid4())
        set_word(WORDS["4a"])
        launch(name, ["--session-id", sid])
        say(name, UNRELATED)
        tmux("send-keys", "-t", name, "-l", "/exit")
        tmux("send-keys", "-t", name, "Enter")
        for _ in range(60):
            time.sleep(1)
            if tmux("has-session", "-t", f"={name}") == "" and subprocess.run(
                    ["tmux", "has-session", "-t", f"={name}"]).returncode != 0:
                break
        set_word(WORDS["4b"])
        launch(name, ["--resume", sid])
        notes.append(f"session-id: {sid}")
        notes.append(f"期待: {WORDS['4a']}（{WORDS['4b']} なら書き換えが再開で入った）")
    elif case == "5":
        set_word(WORDS["4b"])
        launch(name, [])
        notes.append(f"期待: {WORDS['4b']}")
    text = say(name, QUESTION)
    found = [w for w in WORDS.values() if w in text.split(QUESTION)[-1]]
    notes.append(f"回答に出た合言葉: {found or 'なし'}")
    log.write_text("\n".join(notes) + "\n\n---- capture-pane ----\n" + text, encoding="utf-8")
    print("\n".join(notes))
    tmux("kill-session", "-t", f"={name}")


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
