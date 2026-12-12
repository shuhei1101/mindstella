# Python のモジュールの依存の向きを import-linter で検査し、lint に組み込む

## 概要

開発者が、サーバーの Python（`plugins/mindstella/skills/mindmap/scripts`）のモジュールの依存の向きがモジュール構成の記載から外れたことを、lint の全件実行で検知できるようになる。

## 背景

[Issue #857](https://github.com/shuhei1101/mindstella/issues/857) の要望。[#856](https://github.com/shuhei1101/mindstella/pull/856)（起点 [Issue #848](https://github.com/shuhei1101/mindstella/issues/848)）で、要望に含まれないためスコープ外とした項目。
knowledge の規約『スタイル』（`python-core-style`）のツール構成は、依存の向きの検査に import-linter（layers 契約）を挙げ、設定の原本を `pyproject.toml` とする。
今は ruff と basedpyright だけで lint（TL-7）を実行しており、モジュールの間の import の向きは検査していない。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | `scripts` の依存の向きの契約と import-linter の導入の計画書 |
