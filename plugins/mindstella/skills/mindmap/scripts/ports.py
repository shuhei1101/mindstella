"""常駐サーバーと project-index の既定の待ち受けのポート。

依存が統一される前のシステムの `python3` からも import するため、Python 3.8 で読み込める構文だけで記載し、何も import しない。
"""

# `MINDSTELLA_PORT` が無いか空のときに常駐サーバーが待ち受け、起動・確認・フックが接続するポート
MINDSTELLA_DEFAULT_PORT = 8784

# `PROJECT_INDEX_PORT` が無いときに接続する project-index のポート
PROJECT_INDEX_DEFAULT_PORT = 8786
