# 現在の Sprint の 3 件の束（結合テストの同時実行でのポートの重なり・停止時の MCP ツールの応答の喪失・再起動中のユニットの書き換えの修復）

## 概要

結合テストを同時に実行しても必ず自分のサーバーへ接続し、常駐サーバーの停止時に処理中のツールの応答が失われず、再起動中にユニットが書き換えられても正しいプラグインと環境変数で動き続けるようにする。

## 背景

束の親 [Issue #977](https://github.com/shuhei1101/mindstella/issues/977) の要望で、子 Issue 3 件を対応する。

- [#975](https://github.com/shuhei1101/mindstella/issues/975): 独立した pytest を同時に実行すると、テスト用サーバーのポートが重なり、別のプロセスのサーバーへ接続したまま fail か pass になる。[#971](https://github.com/shuhei1101/mindstella/pull/971) の作業で見つかった。
- [#976](https://github.com/shuhei1101/mindstella/issues/976): `server_stop` の応答を受け取れずに `SSE stream ended without a response` になることがある。[#971](https://github.com/shuhei1101/mindstella/pull/971) の結合テストで 1 回発生した。
- [#970](https://github.com/shuhei1101/mindstella/issues/970): [#958](https://github.com/shuhei1101/mindstella/pull/958) の反映作業で、起動のロックを取らない更新前の起動フックがユニットを書き換え、確認が止まった。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書（テストの土台を含む） |
