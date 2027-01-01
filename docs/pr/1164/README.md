# test.yml の uv の依存のキャッシュを、.venv から uv のキャッシュのみに変更する

## 概要

テストの workflow が、`.venv` をキャッシュせず、uv のキャッシュから毎回作成するようにする。

## 背景

[Issue #1163](https://github.com/shuhei1101/mindstella/issues/1163) の要望。
knowledge の規約『Git フックと CI で動かすもの』の `cache-01` が、[knowledge#836](https://github.com/shuhei1101/knowledge/pull/836) で、uv のキャッシュのみをキャッシュするルールに変わった。
今の `test.yml` は、`.venv` を `node_modules` などとまとめてキャッシュしており、変更後の規約に合わない。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 終了の条件・インターフェース定義設計で決める論点・変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | workflow・設計書・E2E テストの変更方針 |
| [反映作業](./反映作業/index.yaml) | workflow の E2E テストの実行 |
