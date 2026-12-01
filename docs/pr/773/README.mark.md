# 表のセルの動画・音声の再生、スレッドの見出しのはみ出し、PR ドキュメントの配信、詳細パネルの元の場所へ移るボタンをまとめて対応する

## 概要

利用者が、表のセルの中に埋め込んだ動画・音声を再生のボタンから再生でき、スレッドの見出しをコメントのパネルの中で参照でき、詳細パネルで開いている項目の一覧の場所へ移れるようにする。
あわせて、作業 PR の PR ドキュメント・進捗のリンクを dev-docs の画面で開けるようにする。

## 背景

[Issue #772](https://github.com/shuhei1101/mindstella/issues/772) は次の Sprint の 4 件を 1 つの作業 PR で対応する束の親。

| Issue | 背景 |
| --- | --- |
| [#767](https://github.com/shuhei1101/mindstella/issues/767) | mdmark が表のセルの中の動画・音声を再生のボタン（`data-media-src`）にするが、プレビューの本文のパスの置き換えが `data-media-src` を対象にしておらず、再生のダイアログが配信に無いパスを要求する（利用者の指摘 TH-112） |
| [#764](https://github.com/shuhei1101/mindstella/issues/764) | コメントのパネルのスレッドの見出しがパネルの右端からはみ出し、向ける項目の ID が「D-」と「9」に折り返す（利用者の指摘 TH-25） |
| [#769](https://github.com/shuhei1101/mindstella/issues/769) | `project-index.yaml` が `docs/pr/**` を除外していて、作業 PR の本文の PR ドキュメントのリンクが GitHub のファイルになる（[shuhei1101/ai-monitor#3880](https://github.com/shuhei1101/ai-monitor/pull/3880) のスコープ外から切り出した） |
| [#759](https://github.com/shuhei1101/mindstella/issues/759) | 詳細パネルのリンクで別の種類の項目へ移ると、左の一覧はタブが切り替わらず、開いている項目が一覧のどこにあるか分からない（話し合いの決定 D-15・利用者の指摘 TH-33） |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書（#767・#764・#759） |
