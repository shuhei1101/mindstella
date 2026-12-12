# Python の型検査（basedpyright）と Any の検知を導入し、記録を TypedDict で扱う

## 概要

開発者が、Python（`plugins/mindstella/`）のキーの名前・型の誤りと記録のスキーマとのずれを、型検査でコードを記載した時点に検知できるようになる。新規の `Any` は lint と型検査で止まる。

## 背景

[Issue #848](https://github.com/shuhei1101/mindstella/issues/848) の要望。[#846](https://github.com/shuhei1101/mindstella/pull/846) の点検で、knowledge の規約『スタイル』（`python-core-style`）・『型ヒント』（`python-core-type-hint`）・『TypeScript 風 Python』（`python-architecture-typescript-style`）からの逸脱が分かった。
Python は型検査を設定・実行しておらず、ruff の `select` に `ANN` が無い。
`Any` は 58 ファイルで 557 か所使用し、理由のコメントは 0 件。
記録の項目はスキーマ（`plugins/mindstella/skills/mindmap/schemas/*.schema.json`）を持つのに、コードは `dict[str, Any]`（418 か所）のまま関数の間で指定している。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | Python（`scripts/`・`migrations/`）の型検査の導入・`Any` の検知・記録の `TypedDict` の計画書 |
