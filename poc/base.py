"""PoC の共通の場所と環境変数。"""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/mindstella/src"))
BASE = Path.home() / ".local/share/mindstella-poc-1155"
KEEP = ("HOME", "PATH", "USER", "LANG", "SHELL", "LOGNAME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
ENV = {k: os.environ[k] for k in KEEP if k in os.environ} | {"TERM": "xterm-256color"}
