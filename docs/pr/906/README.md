# 外部タブ・files/ の検証値・パネル幅の上限・設定画面の compact_docs と表・規約ページの本文・結合テストの fail を対応する

## 概要

次の Sprint の 9 件（束 #905）を 1 つの作業 PR で対応する。
利用者がプレビューで外部の資料を「外部」タブで分けて参照し、資料とコメントの領域を画面の幅の 9/10 まで広げ、設定の画面で `compact_docs` と関連する場所を編集できるようにする。
あわせて、`files/` の配信に検証の値を付け、開発ドキュメントの画面の規約のページに項目の本文を出し、間欠的・環境依存で fail する結合テストを毎回 pass させる。

## 背景

[Issue #905](https://github.com/shuhei1101/mindstella/issues/905) の要望（子は [#875](https://github.com/shuhei1101/mindstella/issues/875)・[#904](https://github.com/shuhei1101/mindstella/issues/904)・[#874](https://github.com/shuhei1101/mindstella/issues/874)・[#881](https://github.com/shuhei1101/mindstella/issues/881)・[#883](https://github.com/shuhei1101/mindstella/issues/883)・[#887](https://github.com/shuhei1101/mindstella/issues/887)・[#898](https://github.com/shuhei1101/mindstella/issues/898)・[#886](https://github.com/shuhei1101/mindstella/issues/886)・[#869](https://github.com/shuhei1101/mindstella/issues/869)）。

| 子 | 背景 |
| --- | --- |
| #875 | パネルの幅の上限は [#725](https://github.com/shuhei1101/mindstella/issues/725) で 2/3、[#746](https://github.com/shuhei1101/mindstella/issues/746) で 4/5 に広げたが、資料の表や動画を大きく表示するにはまだ足りない |
| #874 | `files/` の応答は `ETag`・`Last-Modified` を持たず、資料を開くたびに動画の全体を読み込み直す。記録の JSON（`/records`）は既に `ETag` で `304` を返却する |
| #904 | Python 3.12 の環境で、PyYAML の traceback が `ids_unreadable` の行を `STDERR_KEEP_LINES`（200 行）の外へ押し出して fail する（3.14 では pass） |
| #881 | 負荷の高い端末で TL-4 の範囲を連続実行すると、音声入力の結合テストが固定時間の待ちのために時々 fail する |
| #883 | [#748](https://github.com/shuhei1101/mindstella/issues/748) の対応後も、`_wait_ready` が tmux から終了コードを読めず 502 `launch` を返却することがある |
| #887 | [#884](https://github.com/shuhei1101/mindstella/issues/884) で追加した `project-index.yaml` の `rule` の行が変換を持たず、規約のページで項目の本文が描かれない |
| #898 | 設定の画面の「関連する場所」の表で、Storybook ではセルに入力欄と削除のボタンが出ない（[#742](https://github.com/shuhei1101/mindstella/pull/742) で入れた `render` と `createPortal` の作り） |
| #886 | [#873](https://github.com/shuhei1101/mindstella/issues/873) で追加した `compact_docs` は `update_settings` でしか書き換えられない |
| #869 | 外部の資料（[#813](https://github.com/shuhei1101/mindstella/issues/813)）がワークスペースで作った資料と同じ一覧に並び、札でしか区別できない |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書（#875・#898・#886・#869・#881） |
| [サーバー](./サーバー.mark.md) | サーバーの計画書（#874・#904・#883） |
