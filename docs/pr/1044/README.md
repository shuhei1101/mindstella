# ruff の規則を knowledge の標準テンプレートに合わせ、既存の違反を修正する

## 概要

Python の lint を knowledge の規約の規則で動かし、新規の違反が検査で失敗する状態にする。
このリポジトリに合わない規則は、理由を記載して除外する。

## 背景

[Issue #1015](https://github.com/shuhei1101/mindstella/issues/1015) の要望。
`pyproject.toml` の `[tool.ruff.lint]` の `select` に、規約『pyproject.toml 標準テンプレート』の規則の一部が無い。

関連する Issue / PR は次のとおり。

- [#284](https://github.com/shuhei1101/mindstella/pull/284): ruff の導入時に、`I`・`N802`・`S310` などの追加を予定なしとした。この PR で、その後の規約に合わせて見直す
- [#1013](https://github.com/shuhei1101/mindstella/pull/1013): 型検査に関わる `PGH003`・`FBT` を追加し、残りの規則をこの Issue に切り出した
- [#1040](https://github.com/shuhei1101/mindstella/pull/1040): `per-file-ignores` に記録した `FBT` の違反を全て修正した

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | Python の lint の計画書 |
