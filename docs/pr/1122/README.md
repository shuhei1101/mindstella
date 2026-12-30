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
| 変わった規約・テンプレート・判定・観点（v0.3.0 と v0.4.0 の本文の差分） | 従っていない成果物は無い。変更の大半は `dev/` から `docs/` へのパスの変更と、エージェントの作業手順で、成果物に関わる変更（公開範囲・文書の配置・モックの配置・プロジェクトの `CLAUDE.md` と `README.md` の書式）には準拠済み。フォルダ構成の設計書は #468 が受け持つ |
| 変わったフェーズ手順（v0.4.0 で追加された文のうち、成果物の配置・配信元・スキーマに触れるもの） | エージェントの動作は、設計書の参照と書き込みを project-index のツールで行い、作業 PR の表を MCP で記載する形に変わった。mindstella の配信元の設定とスキーマの参照は、どちらにも対応済み |
| 開発ドキュメントの画面 | タブ・サイドバー・文書の表示を `1280x800`・`768x1024`・`390x844` で確認し、変更による崩れは無い |

<!-- /table -->

## テスト結果

### 単体

なし。
MindStella のコードを変えないため、規約『V字モデル』の対応表で関係する単体テストは無い。

### 結合テストの実行範囲

結合テストは実行しない。
変更したファイルは、配布物の追従のバージョン・公開サイトの共通部品と設定・文書の管理用の YAML・配信元の設定・PR ドキュメントのみで、参照する結合テストが無い（影響しない）。
結合テストに出てくる `project-index.yaml` は、ワークスペースとエージェントフローの別のファイルで、リポジトリの直下のファイルではない。

#### 結合テスト（バック）（TL-3）

<!-- table: {"kind": "data"} -->

| 変更したファイル | 結果 | 実行する結合テスト | 結合テストが無いエントリーポイント |
| --- | --- | --- | --- |
| `ai-monitor-theme.yaml` | R7 | - | - |
| `ai-monitor-version.ini` | R7 | - | - |
| `docs/_config.yml` | R7 | - | - |
| `docs/_theme/_data/nav.project.yml` | R7 | - | - |
| `docs/_theme/_includes/sidebar-source.html` | R7 | - | - |
| `docs/_theme/_includes/tab-link.html` | R7 | - | - |
| `docs/_theme/_layouts/default.html` | R7 | - | - |
| `docs/_theme/assets/app.js` | R7 | - | - |
| `docs/_theme/assets/style.css` | R7 | - | - |
| `docs/_theme/llms.txt` | R7 | - | - |
| `docs/guide/files.yml` | R7 | - | - |
| `docs/mock/files.yml` | R7 | - | - |
| `docs/pr/1122/README.md` | R7 | - | - |
| `docs/pr/1122/requirements.yaml` | R7 | - | - |
| `docs/pr/1122/tasks.yaml` | R7 | - | - |
| `docs/pr/1122/反映作業/index.yaml` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/common.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/dry-run.log` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/実行.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/疎通確認.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/確認.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/複製での実行.log` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/起動確認.log` | R7 | - | - |
| `docs/pr/1122/要件.mark.md` | R7 | - | - |
| `docs/pr/files.yml` | R7 | - | - |
| `files.yml` | R7 | - | - |
| `frontend/files.yml` | R7 | - | - |
| `plugins/mindstella/files.yml` | R7 | - | - |
| `project-index.yaml` | R7 | - | - |
| `schemas/files.schema.yaml` | R7 | - | - |
| `schemas/pr-tasks.schema.yaml` | R7 | - | - |
| `tests/files.yml` | R7 | - | - |

<!-- /table -->

#### 結合テスト（フロント）（TL-4）

<!-- table: {"kind": "data"} -->

| 変更したファイル | 結果 | 実行する結合テスト | 結合テストが無いエントリーポイント |
| --- | --- | --- | --- |
| `ai-monitor-theme.yaml` | R7 | - | - |
| `ai-monitor-version.ini` | R7 | - | - |
| `docs/_config.yml` | R7 | - | - |
| `docs/_theme/_data/nav.project.yml` | R7 | - | - |
| `docs/_theme/_includes/sidebar-source.html` | R7 | - | - |
| `docs/_theme/_includes/tab-link.html` | R7 | - | - |
| `docs/_theme/_layouts/default.html` | R7 | - | - |
| `docs/_theme/assets/app.js` | R7 | - | - |
| `docs/_theme/assets/style.css` | R7 | - | - |
| `docs/_theme/llms.txt` | R7 | - | - |
| `docs/guide/files.yml` | R7 | - | - |
| `docs/mock/files.yml` | R7 | - | - |
| `docs/pr/1122/README.md` | R7 | - | - |
| `docs/pr/1122/requirements.yaml` | R7 | - | - |
| `docs/pr/1122/tasks.yaml` | R7 | - | - |
| `docs/pr/1122/反映作業/index.yaml` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/common.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/dry-run.log` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/実行.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/疎通確認.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/確認.py` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/複製での実行.log` | R7 | - | - |
| `docs/pr/1122/反映作業/各プロジェクトのスキーマの参照への移行/起動確認.log` | R7 | - | - |
| `docs/pr/1122/要件.mark.md` | R7 | - | - |
| `docs/pr/files.yml` | R7 | - | - |
| `files.yml` | R7 | - | - |
| `frontend/files.yml` | R7 | - | - |
| `plugins/mindstella/files.yml` | R7 | - | - |
| `project-index.yaml` | R7 | - | - |
| `schemas/files.schema.yaml` | R7 | - | - |
| `schemas/pr-tasks.schema.yaml` | R7 | - | - |
| `tests/files.yml` | R7 | - | - |

<!-- /table -->
