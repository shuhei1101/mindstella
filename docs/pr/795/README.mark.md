# 次の Sprint の画面の修正 6 件の束（スクロールの戻り・資料を開く時間・選んだ単語の検索・開き直しのボタン・コメントのバッジ・返信の表示の区切り）

## 概要

利用者が、本文の長い資料をスクロール位置を失わずに参照し、リンクから資料を 1 秒以内に開き、本文で選んだ文字列で全体を検索し、クローズしたワークスペースを画面から開き直せるようになる。
コメント数のバッジが利用者のレビュー中の書き込みの数を出し、AI の返信が記録の修正と同時に見えるようになる。

## 背景

[#794](https://github.com/shuhei1101/mindstella/issues/794) は、次の Sprint の未着手の行を 1 つの作業 PR で対応する束の親。

| Issue | 要望 |
| --- | --- |
| [#791](https://github.com/shuhei1101/mindstella/issues/791) | 本文の長い資料の区画を最下部までスクロールしても先頭へ戻ることがあり、結合テスト `test_normal_when_doc_keeps_page_height` が 2〜3 回に 1 回失敗する。[#742](https://github.com/shuhei1101/mindstella/pull/742) の作業中に見つかり、develop でも再現する |
| [#749](https://github.com/shuhei1101/mindstella/issues/749) | [#627](https://github.com/shuhei1101/mindstella/issues/627) の残り。[#745](https://github.com/shuhei1101/mindstella/pull/745) の計測でリンクから資料を切り替える時間が 1.24〜1.82 秒で、1 秒以内を満たしていない。原因の [shuhei1101/mdmark#840](https://github.com/shuhei1101/mdmark/issues/840) と [#737](https://github.com/shuhei1101/mindstella/issues/737) は完了済み |
| [#245](https://github.com/shuhei1101/mindstella/issues/245) | 本文の文字列を選んだときの起点がコメントのボタンだけで、選んだ単語を検索するには検索欄に打ち直している。アイコンだけのボタンにする分は [#332](https://github.com/shuhei1101/mindstella/pull/332) で解消済み |
| [#603](https://github.com/shuhei1101/mindstella/issues/603) | [#601](https://github.com/shuhei1101/mindstella/pull/601) で開き直しの API（`POST /workspaces/{id}/reopen`）を追加したが、画面には開き直しのボタンが無い |
| [#735](https://github.com/shuhei1101/mindstella/issues/735) | コメント数のバッジが、AI の返信や取り込み済みの書き込みも数え、利用者が今回付けたコメントの数と合わない |
| [#698](https://github.com/shuhei1101/mindstella/issues/698) | AI の返信（`reply`・`new_thread`）は書き込んだ時点で画面に出るが、記録の修正は `commit` でまとまるため、修正より先に返信だけが見える |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と子 Issue ごとの終了の条件 |
| [プレビュー](./プレビュー.mark.md) | スクロール・資料を開く時間・選んだ文字列の検索・開き直しのボタン・コメント数のバッジ・返信の表示の計画書 |
| [サーバー](./サーバー.mark.md) | 返信の公開の区切りと、画面からの開き直しの経路の計画書 |
| [スキル](./スキル.mark.md) | コメントの取り込みのエージェントフローの commit の手順の計画書 |
