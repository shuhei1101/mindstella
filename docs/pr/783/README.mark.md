# 録音中の再生で録音を止めず、接続の状態の表示の結合テストを安定させ、プレビューの画面の検出を解消する（束 #782）

## 概要

利用者が、録音中に資料の動画・音声の再生を押しても録音を失わず、録音中であることの通知を受けられるようにする。
あわせて、常駐サーバーを立ち上げ直した後の接続の状態の表示の結合テストを毎回 pass させ、プレビューの画面で検出される固定の領域の高さ・全文を表示できない省略・カードの入れ子を解消する。

## 背景

[Issue #782](https://github.com/shuhei1101/mindstella/issues/782) は次の Sprint の 3 件を 1 つの作業 PR で対応する束の親。

| Issue | 背景 |
| --- | --- |
| [#775](https://github.com/shuhei1101/mindstella/issues/775) | 録音中に資料に埋め込んだ動画・音声の再生を押すと録音が止まり、それまで話した内容が失われる。モジュール構成『プレビュー / voice-store』は録音中の再生を扱っていない（話し合いの下書き A-87・利用者の指摘 TH-151） |
| [#780](https://github.com/shuhei1101/mindstella/issues/780) | 結合テスト `test_error_when_server_stopped` が、常駐サーバーを立ち上げ直した後にトップバーの接続の状態が 10 秒以内に消えずに時々 fail する（作業 PR [#773](https://github.com/shuhei1101/mindstella/pull/773) のレビューで見つけた） |
| [#760](https://github.com/shuhei1101/mindstella/issues/760) | プレビューの画面に `detect_screen_issues` と Impeccable をかけると、固定の領域の高さ・全文を表示できない省略・カードの入れ子が検出される（作業 PR [#753](https://github.com/shuhei1101/mindstella/pull/753) のレビューで見つけた） |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書（#775・#780・#760） |
