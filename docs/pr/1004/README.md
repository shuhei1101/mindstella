# thread-ids.ts の関数の引数と既定値を規約に合わせ、位置引数の検査を ESLint に追加する

## 概要

`thread-ids.ts` にある関数の引数と既定値を規約に合わせ、画面のコードに位置引数を 2 つ以上受ける `export` の関数が増えない状態にする。

## 背景

[Issue #990](https://github.com/shuhei1101/mindstella/issues/990) の要望。
[#988](https://github.com/shuhei1101/mindstella/pull/988) のレビューで報告された、対象外の逸脱である。

- `thread-ids.ts` は、規約『コーディング全般における規約』の `constant-01` と、規約『TypeScript のスタイル』の `function-args-02` から外れている
- 位置引数の逸脱はほかのファイルにもあり、検出する lint が無い

関連する Issue は次のとおり。

- [#889](https://github.com/shuhei1101/mindstella/issues/889): 型検査と ESLint の設定を同じ規約に合わせる作業（未着手）。`eslint-suppressions.json` の導入が重なる
- [#815](https://github.com/shuhei1101/mindstella/issues/815): 違反が多い規約を、lint で止める設定と段階的な修正で扱う方針を定めた点検

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
