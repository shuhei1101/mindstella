# 現在の Sprint の 2 件の束（コメントの通知の入力のやり直しと止まったセッションの見回り・結合テスト test_normal_when_usage_over_threshold の間欠的な fail）

## 概要

利用者がプレビューから送信したコメントの通知が、必ず Claude Code に届き、セッションが動き出すようになる。
あわせて、利用枠の切り替えによる再起動の結合テストが、端末の負荷が高い状態でも毎回 pass するようになる。

## 背景

[#1085](https://github.com/shuhei1101/mindstella/issues/1085) の要望。現在の Sprint の 2 件（[#1083](https://github.com/shuhei1101/mindstella/issues/1083)・[#1084](https://github.com/shuhei1101/mindstella/issues/1084)）を 1 つの作業 PR で対応する。

| Issue | 必要な理由 |
| --- | --- |
| [#1083](https://github.com/shuhei1101/mindstella/issues/1083) | 2026-12-27 に、通知が入力欄に残ったままセッションが約 7 時間と約 34 分止まった。暫定対応（[da997001](https://github.com/shuhei1101/mindstella/commit/da997001)）で貼り付けの上限を 10 秒に延ばしたが、上限を過ぎると止まる経路は残っている |
| [#1084](https://github.com/shuhei1101/mindstella/issues/1084) | 常駐サーバーが応答の終了を待たずに Claude Code を止め、結合テストがまれに fail する。実際の利用でも応答の途中で止まる可能性がある |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | 通知の入力・見回り・応答の途中の判定の計画書 |
| [プラグイン](./プラグイン.mark.md) | 割り込みのフックの計画書 |
