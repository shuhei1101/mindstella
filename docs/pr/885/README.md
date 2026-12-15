# 今の Sprint の 3 件の束（一時の常駐サーバーの本番のゲートウェイへの登録・利用者に届かない依頼と報告・圧縮の後の指示の注入）

## 概要

検証・反映作業で起動する一時の常駐サーバーが本番の shuhdev-gateway に登録せず、途中で止まってもプロセスと登録が残らないようにする。
MindStella のセッションが、手番ごとにしたことと利用者が次にすることを、利用者が参照するスレッドか検討事項に残すようにする。
自動の圧縮の後に、手順書を参照し直す指示と、ワークスペースごとに指定した文書を注入する。

## 背景

[Issue #884](https://github.com/shuhei1101/mindstella/issues/884) は今の Sprint の 3 件の束の親。

- [#876](https://github.com/shuhei1101/mindstella/issues/876): PR [#837](https://github.com/shuhei1101/mindstella/pull/837) の反映作業で起動した一時の常駐サーバーが、`MINDSTELLA_PREVIEW_START_HOOK` を引き継いで本番の shuhdev-gateway に登録し、片付けられずに残って本番のワークスペースの画面が 3 日間 500 を返却した。[#840](https://github.com/shuhei1101/mindstella/issues/840) で追加した `MINDSTELLA_ISOLATED` は起動時の照合だけを止め、配信の開始・終了のフックは止めない
- [#871](https://github.com/shuhei1101/mindstella/issues/871): 利用者が MindStella で参照するのはスレッドのコメントと未決定の検討事項だけで、タスクは参照しない。案の選択だけの手番でスレッドへ返信せず、利用者に頼む作業をタスクの保留にだけ記載したため、利用者は次にすることが分からなかった
- [#873](https://github.com/shuhei1101/mindstella/issues/873): 動画作成のワークスペースで、圧縮の後に要約だけで作業を続け、動画作成の手順を参照し直さずに工程を飛ばした。SessionStart（compact）の注入は「必ず守ること」を含む（[#734](https://github.com/shuhei1101/mindstella/issues/734)）が、手順書を参照し直す指示と、ワークスペースごとに指定した文書は含まない

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | 一時の常駐サーバーのフックと片付け・圧縮の後の注入・ワークスペースの設定のキーの計画書 |
| [プラグイン](./プラグイン.mark.md) | エージェントフロー・最初の決まり・注入文とシステムプロンプトのプロンプトファイルの計画書 |
