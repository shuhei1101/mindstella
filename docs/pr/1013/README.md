# 型検査の設定を knowledge の規約に合わせ、既存の違反をベースラインと抑止の一覧に記録する

## 概要

Python と TypeScript の型検査を knowledge の規約の設定で動かし、新規の違反が検査で失敗する状態にする。
既存の違反は、減らす方向にのみ更新できる記録に残す。

## 背景

[Issue #889](https://github.com/shuhei1101/mindstella/issues/889) の要望。
knowledge の規約（2026-12-16 の更新）と、このリポジトリの型検査の設定が食い違っている。

関連する Issue / PR は次のとおり。

- [#868](https://github.com/shuhei1101/mindstella/pull/868): basedpyright のベースラインを廃止し、違反を記録せずに修正する運用にした。この PR で、規約のベースライン運用に変更する
- [#1004](https://github.com/shuhei1101/mindstella/pull/1004): `eslint-suppressions.json` を導入した。この PR で、追加する規則の違反を同じファイルに記録する

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | Python の型検査の計画書 |
| [プレビュー](./プレビュー.mark.md) | TypeScript の型検査の計画書 |
