# 現在の Sprint の 4 件の束（ローカルルールへの書き込みの読み上げ名・詳細パネルの長いタイトルの折り返し・左のパネルとドロワーを閉じた後のフォーカス・負荷が高い間の音声入力の結合テストの時間切れ）

## 概要

プレビューの利用者が、左のパネル・絞り込みのドロワーなどを閉じた後に、開いたボタンから操作を続けられるようにする。
長い URL を含むタイトルを詳細パネルの幅で折り返し、ローカルルールへの書き込みの読み上げ名を画面の表示に合わせる。
音声入力の結合テストは、負荷の高い端末でも pass するようにする。

## 背景

束の親 [Issue #1023](https://github.com/shuhei1101/mindstella/issues/1023) の要望で、子 Issue 4 件に対応する。

- [#1020](https://github.com/shuhei1101/mindstella/issues/1020): [#1017](https://github.com/shuhei1101/mindstella/pull/1017) の作業中に見つかった不具合。同じ行の中で、チェックボックスは「CLAUDE.md へのコメント」、「修正」「削除」は「local-rule へのコメント」になる
- [#1010](https://github.com/shuhei1101/mindstella/issues/1010): [#1006](https://github.com/shuhei1101/mindstella/pull/1006) の作業中に見つかった不具合。画面の横幅を見直した [#706](https://github.com/shuhei1101/mindstella/issues/706) の対象から漏れていた可能性が高い
- [#1003](https://github.com/shuhei1101/mindstella/issues/1003): [#1001](https://github.com/shuhei1101/mindstella/pull/1001) の結合テストで見つかった、規約『キーボード操作』の逸脱。モーダルの同じ型の不具合は [#965](https://github.com/shuhei1101/mindstella/pull/965) で修正済み
- [#1021](https://github.com/shuhei1101/mindstella/issues/1021): [#1017](https://github.com/shuhei1101/mindstella/pull/1017) の結合テスト（フロント）の全件実行で 4 件が失敗した。単独の再実行では pass する

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | 読み上げ名・折り返し・フォーカス・音声入力の結合テストの計画書 |
