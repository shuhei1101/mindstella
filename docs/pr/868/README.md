# basedpyright のベースラインに残る既存の型検査の違反を解消し、ベースラインを空にする

## 概要

開発者が、Python（`plugins/mindstella/skills/mindmap/`・`tests/`）の全てのファイルで、basedpyright の strict の型検査の違反をベースラインに頼らずに検知できるようになる。

## 背景

[Issue #864](https://github.com/shuhei1101/mindstella/issues/864) の要望。[#856](https://github.com/shuhei1101/mindstella/pull/856)（起点 [Issue #848](https://github.com/shuhei1101/mindstella/issues/848)）で basedpyright を strict で導入したとき、既存の違反を `.basedpyright/baseline.json` に記録した。
[#863](https://github.com/shuhei1101/mindstella/pull/863)（起点 [Issue #858](https://github.com/shuhei1101/mindstella/issues/858)）で明示の `Any`（`reportExplicitAny`）は解消したが、`develop`（[310477ae](https://github.com/shuhei1101/mindstella/commit/310477ae)）のベースラインには、ほかの規則の違反が 144 ファイル 1381 件残る。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | `scripts/`・`migrations/` と、サーバーを検証するテスト・テストの共通の部品の型検査の違反の解消の計画書 |
| [プレビュー](./プレビュー.mark.md) | プレビューを検証する Python のテスト（`tests/integration/preview/`・`tests/integration/storybook_react/`）の型検査の違反の解消の計画書 |
