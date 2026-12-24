# 型検査と lint の記録済みの違反を修正し、ベースラインと抑止の一覧の記録を減らす

## 概要

型検査（basedpyright）と lint（ruff・ESLint）の記録済みの違反を修正し、記録を減らす。
画面とサーバーの動作は変更しない。

## 背景

[Issue #1014](https://github.com/shuhei1101/mindstella/issues/1014) の要望。
記録した違反は検査で失敗しないため、修正するまで残り続ける。

- [#1013](https://github.com/shuhei1101/mindstella/pull/1013) は、型検査と lint の設定を knowledge の規約に合わせ、既存の違反を記録した。この PR は、記録した違反を修正する
- [#1035](https://github.com/shuhei1101/mindstella/pull/1035) は、`eslint-suppressions.json` の `local/object-params` の記録を 0 件にした

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | Python の違反の修正の計画書 |
| [プレビュー](./プレビュー.mark.md) | TypeScript の違反の修正の計画書 |
