# Python に残る既存の明示の Any を解消し、basedpyright のベースラインと ruff の per-file-ignores から除く

## 概要

開発者が、Python（`plugins/mindstella/skills/mindmap/`・`tests/`）の全てのファイルで、明示の `Any` を型検査と lint で検知できるようになる。

## 背景

[Issue #858](https://github.com/shuhei1101/mindstella/issues/858) の要望。[#856](https://github.com/shuhei1101/mindstella/pull/856)（起点 [Issue #848](https://github.com/shuhei1101/mindstella/issues/848)）で basedpyright と ruff の `ANN` を導入したとき、記録の型を受けないモジュール（常駐サーバーの文脈 `ctx`・移し替え・お気に入り・起動・通知など）とテストの既存の明示の `Any` は、`.basedpyright/baseline.json` と `pyproject.toml` の `[tool.ruff.lint.per-file-ignores]` に記録して残した。
`develop` の `.basedpyright/baseline.json` には `reportExplicitAny` が 173 ファイル 1459 件あり、`per-file-ignores` には `ANN401` の行が 94 ファイル分ある。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | `scripts/`・`migrations/` と、サーバーを検証するテスト・テストの共通の部品の明示の `Any` の解消の計画書 |
| [プレビュー](./プレビュー.mark.md) | プレビューを検証する Python のテスト（`tests/integration/preview/`・`tests/integration/storybook_react/`）の明示の `Any` の解消の計画書 |
