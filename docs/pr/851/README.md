# モジュール構成の設計書と実装の公開する名前を突き合わせる検査を追加し、ずれを修正する

## 概要

開発者が、モジュール構成の設計書から実装の公開する名前を漏れなくたどれるようになる。設計書と実装の名前のずれは、単体テストで新規に入る時点で止まる。

## 背景

[Issue #850](https://github.com/shuhei1101/mindstella/issues/850) の要望。[#846](https://github.com/shuhei1101/mindstella/pull/846) の点検で、モジュール構成（`docs/module/`）の `functions`・`constants`・`data_models`・`enums` の `name` と `container` が、`container` が指すコードのトップレベルの名前とずれていることが分かった。コードにあって設計書に無い名前が Python・TS で数百件、設計書にあってコードに無い名前が 2 件、`container` と定義している場所が違う名前が 4 件ある。突き合わせる検査は無い。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | Python（`scripts/`・`migrations/`）のモジュール構成と実装の突き合わせ・ずれの修正の計画書 |
| [プレビュー](./プレビュー.mark.md) | TS（`frontend/`）のモジュール構成と実装の突き合わせ・ずれの修正の計画書 |
