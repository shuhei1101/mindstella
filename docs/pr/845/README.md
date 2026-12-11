# 結合テストのつながらない project-index のポートを、待ち受けないまま押さえた空きポートにする

## 概要

結合テストがつながらない project-index のポートとして使用する値を、bind だけして listen しないソケットで押さえた空きポートにし、`127.0.0.1:1` への接続を待たされる端末でも結合テストを pass させる。

## 背景

[Issue #844](https://github.com/shuhei1101/mindstella/issues/844) の不具合。[PR #843](https://github.com/shuhei1101/mindstella/pull/843) の結合テストの実行で見つかった。`UNREACHABLE_PROJECT_INDEX_PORT = "1"`（`tests/workspace_fixtures.py`）は、WSL2 の端末で接続を拒否されず 10 秒待って `TimeoutError` になり、`test_startup_reconcile.py::test_error_when_project_index_down` が常に fail する（develop でも同じ）。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理・変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | テストの準備の直し方・テスト結果 |
