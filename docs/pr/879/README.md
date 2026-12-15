# セッションの土台と追加のシステムプロンプト・新規の会話での起動し直しを入れ、書き込みの前の検査を check に合わせる

## 概要

MindStella のセッションに、全てのワークスペースに入る土台のシステムプロンプトと、ワークスペースごとに追加するシステムプロンプトを起動のときに入れ、書き換えた後に画面のボタンと MCP の `restart_session` から新規の会話で起動し直せるようにする。
あわせて、`write_docs` の書き込みの前の検査を `check` と同じ決まりにし、採用した案の無い決定済みの検討事項と、種類が使用できない関連を書き込めなくする。

## 背景

[Issue #878](https://github.com/shuhei1101/mindstella/issues/878) は今の Sprint の 2 件の束の親。

- [#867](https://github.com/shuhei1101/mindstella/issues/867): セッションに文を入れられる場所は `rules.yaml`・ワークスペースの CLAUDE.md・SessionStart の注入文・進め方の文書で、システムプロンプトは無い。セッションの作成は `--append-system-prompt` を渡さない。MCP の `restart_session` は `resume` を持たず、画面ではアカウントの切り替えでだけ新規の会話を選べる。後続の [shuhei1101/aituber#484](https://github.com/shuhei1101/aituber/issues/484) が、制作の種類ごとの追加する文をこの指定で入れる
- [#872](https://github.com/shuhei1101/mindstella/issues/872): project-index の `write_docs` が検査に使用するワークスペースの記録のスキーマは、決定済みの検討事項に採用した案を求めず、資料の `related[].type` に `parent` を受け付ける。後の `check` はどちらも違反にするため、書き込めた記録を画面と `check` で読めなくなる

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [サーバー](./サーバー.mark.md) | セッションの作成・起動し直し・ワークスペースの作成の引数と、記録のスキーマ・点検の計画書 |
| [プラグイン](./プラグイン.mark.md) | 土台のシステムプロンプトのプロンプトファイルの計画書 |
| [プレビュー](./プレビュー.mark.md) | 新規の会話で起動し直すボタンの計画書 |
