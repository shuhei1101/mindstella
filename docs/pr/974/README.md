# 次の Sprint の 4 件の束（並列の全件実行で時間切れになる結合テスト 2 件・mermaid の読み込み後の本文の再描画・返信したスレッドのクローズのシナリオ・外部 API の設計書のリンク切れ）

## 概要

利用者がプレビューの本文で開いた目次とツールチップを、図の読み込みで閉じずに使い続けられるようにする。
並列の全件実行で時間切れになる結合テスト 2 件の原因を解消し、実装やリンク先と食い違う設計書を修正する。

## 背景

束の親 [Issue #972](https://github.com/shuhei1101/mindstella/issues/972) の要望で、子 Issue 4 件を対応する。

- [#956](https://github.com/shuhei1101/mindstella/issues/956): 結合テスト（フロント）の並列の全件実行で、2 件が間欠的に時間切れになる。[#861](https://github.com/shuhei1101/mindstella/issues/861) で待つ確認に変更した後も `test_open_latest` が fail したため、評価の早さでは説明できない。
- [#946](https://github.com/shuhei1101/mindstella/issues/946): [#923](https://github.com/shuhei1101/mindstella/pull/923) で、図も差分も持たない詳細パネルの本文は再描画しないように修正した。図を持つ本文と書き込みの本文が残っている。
- [#960](https://github.com/shuhei1101/mindstella/issues/960): [#958](https://github.com/shuhei1101/mindstella/pull/958) のレビューで見つかった。[#812](https://github.com/shuhei1101/mindstella/issues/812) が単一ユースケースの同じ食い違いを修正した際に、複合ユースケースは対象に入っていなかった。
- [#969](https://github.com/shuhei1101/mindstella/issues/969): 相手のリポジトリでページが改名・移動され、設計書のリンク先が無くなった。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
