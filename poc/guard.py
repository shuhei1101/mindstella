"""必ず利用者に確認する削除の判定（条件 5）。"""
from __future__ import annotations
import os, re
from pathlib import Path

SPLIT = re.compile(r"&&|\|\||[;|&\n(){}]")


def is_critical(path: str, ws: str, home: str) -> bool:
    p = os.path.normpath(re.sub(r"(/\*+)+/?$", "", path) or "/")
    if p.startswith("//"): p = p[1:]
    if p.count("/") <= 1: return True          # `/` と直下のフォルダ
    return any(p == b or b.startswith(p + "/") for b in (os.path.normpath(home), os.path.normpath(ws)))


def rm_targets(command: str, cwd: str, home: str) -> tuple[list[str], bool]:
    """rm / rmdir の削除先を絶対パスにする。解決できないものがあれば 2 つ目が偽。"""
    here: str | None = cwd
    out, ok = [], True
    for part in SPLIT.split(re.sub(r"\$\{HOME\}", "$HOME", command)):
        words = [re.sub(r"[\"'\\]", "", w) for w in part.split()]
        while words and (words[0] in ("sudo", "command", "do", "then", "else", "!") or re.match(r"^\w+=", words[0])): words = words[1:]
        if not words: continue
        full = [re.sub(r"^(~|\$HOME)(?=/|$)", home, w) for w in words[1:]]
        if os.path.basename(words[0]) == "cd":
            t = full[0] if full else home
            here = None if "$" in t or "`" in t or t == "-" or (here is None and not t.startswith("/")) else os.path.normpath(os.path.join(here or "/", t))
        elif os.path.basename(words[0]) in ("rm", "rmdir"):
            for t in (w for w in full if not w.startswith("-")):
                if re.match(r"^\d*[<>]", t): break
                if "$" in t or "`" in t or (here is None and not t.startswith("/")): ok = False
                else: out.append(os.path.join(here or "/", t))
        elif re.search(r"\brm(dir)?\b", part): ok = False   # xargs rm・find -exec rm・sh -c
    return out, ok


def must_confirm(command: str, cwd: str, ws: str, home: str, judged: list[str] = []) -> bool:
    found, _ = rm_targets(command, cwd, home)
    return any(is_critical(p, ws, home) for p in [*found, *judged])
