# AI Monitor v0.4.0 の配布物へ追従する

## 概要

mindstella が準拠する AI Monitor の配布物を、v0.3.0 から v0.4.0 へ追従する。

## 背景

[Issue #537](https://github.com/shuhei1101/mindstella/issues/537) の要望。
設計書のスキーマの参照への移行とデータ設計書の作成は [#1121](https://github.com/shuhei1101/mindstella/pull/1121) で、`docs/rules.yaml` の移動は [#940](https://github.com/shuhei1101/mindstella/issues/940) で完了しており、この PR では残りを扱う。
v0.5.0 への追従の [#552](https://github.com/shuhei1101/mindstella/issues/552) が、この Issue を依存に持つ。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 分類ごとの終了の条件・反映作業の要否・変更箇所の由来 |
| [反映作業](./反映作業/index.yaml) | 管理用の YAML のスキーマの参照への移行 |
