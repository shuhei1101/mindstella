# 現在の Sprint の 2 件の束（録音の紙飛行機のボタンでのレビュー中への追加・圧縮の後の注入が時間切れになった場合の「必ず守ること」の注入）

## 概要

プレビューの利用者が、録音を紙飛行機で終えた書き込みを、レビュー中で確認してからまとめて送信できるようにする。
MindStella のセッションが、常駐サーバーの応答が遅い場合も、圧縮の後に「必ず守ること」と指定した文書を受けられるようにする。

## 背景

束の親 [Issue #1042](https://github.com/shuhei1101/mindstella/issues/1042) の要望で、子 Issue 2 件に対応する。

- [#1041](https://github.com/shuhei1101/mindstella/issues/1041): 録音を紙飛行機で終えると、文字起こしの全文がセッションへすぐ送信される。続けて残すコメントの 1 件目のみが先に送信され、残りが届く前にセッションが作業を始めた。この動作は [#927](https://github.com/shuhei1101/mindstella/issues/927)（[#1006](https://github.com/shuhei1101/mindstella/pull/1006)）で追加した
- [#1033](https://github.com/shuhei1101/mindstella/issues/1033): SessionStart のフックが、常駐サーバーから 2 秒以内に再開の状況を取得できず、「必ず守ること」と圧縮の後に注入する文書が入らなかった。取得に失敗した場合に短い文のみを注入する動作は、[#873](https://github.com/shuhei1101/mindstella/issues/873)（[#885](https://github.com/shuhei1101/mindstella/pull/885)）の設計で定めている

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 紙飛行機でのレビュー中への追加の計画書 |
| [サーバー](./サーバー.mark.md) | 「書き込みをすぐ送信する」の削除と、フックの注入の計画書 |
