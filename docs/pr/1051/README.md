# 次の Sprint の 2 件の束（`play` の成否が変わるストーリーの修正・部品設計の args の記載漏れ）

## 概要

Storybook のストーリーの `play` が、繰り返し開いても成功するようにする。
あわせて、部品設計の `args` に記載が無い引数を追加する。

## 背景

束の親 [Issue #1050](https://github.com/shuhei1101/mindstella/issues/1050) の要望で、子 Issue 2 件に対応する。どちらも [#1046](https://github.com/shuhei1101/mindstella/pull/1046) の作業中に見つかった。

- [#1048](https://github.com/shuhei1101/mindstella/issues/1048): 754 件のストーリーを開いた確認で、`play` が失敗するストーリーが見つかった
- [#1047](https://github.com/shuhei1101/mindstella/issues/1047): 部品設計の `events` を修正する際に、`args` の記載漏れが見つかった

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | ストーリー・結合テスト・部品設計の計画書 |
