# frontend/src の位置引数を 2 つ以上受ける関数と関数型を、1 つのオブジェクトで受けるように修正する

## 概要

`frontend/src` に残る、位置引数を 2 つ以上受ける関数と関数型を、1 つのオブジェクトで受けるように修正する。
画面の動作は変更しない。

## 背景

[Issue #1005](https://github.com/shuhei1101/mindstella/issues/1005) の要望。
規約『TypeScript のスタイル』の `function-args-02`（引数が 2 つ以上の場合はオブジェクトで受ける）から外れた既存の関数が残っている。

- [#1004](https://github.com/shuhei1101/mindstella/pull/1004) は、ESLint の規則 `local/object-params` で新規の違反を止め、既存の違反を `eslint-suppressions.json` に記録した。この PR は、記録した違反を修正する
- [#1014](https://github.com/shuhei1101/mindstella/issues/1014) は、同じ `eslint-suppressions.json` にある別の規則の違反を修正する（未着手）

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
