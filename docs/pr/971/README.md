# プレビューの画面が接続した直後の書き換えを、必ず通知する

## 概要

プレビューの画面が書き換えの通知に接続した直後に記録かセッションの状態が変わっても、開いている画面へ必ず通知する。

## 背景

[Issue #968](https://github.com/shuhei1101/mindstella/issues/968) の要望。
`GET /w/{workspace}/api/events` は、比較の起点を読み込み終える前に応答を返却するため、その間の書き換えが起点に含まれて通知されないことがある。
単体テスト `test_stream` が、この競合で全件実行の際に間欠的に fail する。
[Issue #704](https://github.com/shuhei1101/mindstella/issues/704)（[PR #713](https://github.com/shuhei1101/mindstella/pull/713)）は、同じテストが止まり続けずに fail するように変更したが、競合は残っている。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
