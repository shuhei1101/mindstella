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

## 確認の結果

<!-- table: {"kind": "data"} -->

| 確認 | 結果 |
| --- | --- |
| 設計書の検証（`ai_monitor.design_docs validate`） | 違反 0 件 |
| 管理用の YAML の 7 ファイルのスキーマの検査（`design-schemas/v17.0.0`） | 違反 0 件 |
| 公開サイトのビルド（GitHub Pages のビルドのイメージ `jekyll-build-pages:v1.0.13`） | 成功。`rule/`・`agent/`・`launch/`・`glossary/`・`index.yaml`・`files.yml` は出力されない |
| 公開サイトの全ページの描画（Chromium） | 記載方法の警告・スクリプトのエラー・リンク切れが無い |
| 公開サイトの描画時間 | 『コマンド』（表 149 件）は 3.4〜6.2 秒（変更前の公開サイトは 0.9 秒）、『ワークスペースの書式』は 1 秒以内、『動作環境』は 0.2 秒以内。本文をブラウザで描画する方式に変わったことによる |
| 開発ドキュメントの画面 | タブ・サイドバー・文書の表示を `1280x800`・`768x1024`・`390x844` で確認し、変更による崩れは無い |

<!-- /table -->
