# ESLint の規則 local/object-params の検査の対象に、export しない関数を加える

## 概要

位置引数を 2 つ以上受ける `export` しない関数が画面のコードに増えた場合に、lint で検出できる状態にする。

## 背景

[Issue #1039](https://github.com/shuhei1101/mindstella/issues/1039) の要望。
[#1035](https://github.com/shuhei1101/mindstella/pull/1035) のスコープ外から切り出した作業である。

- 規約『TypeScript のスタイル』の `function-args-02` は、`export` の有無に関わらず適用される
- 規則 `local/object-params` は、[#1004](https://github.com/shuhei1101/mindstella/pull/1004) で `export` の関数と関数型のみを対象に追加された
- 既存の違反は [#1035](https://github.com/shuhei1101/mindstella/pull/1035) で修正済みで、外部が引数を決める関数の一覧も確定している

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
