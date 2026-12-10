# 次の Sprint の 6 件の束（起動のコマンドの結合テスト・コメントの取り込みのシナリオ・検索のダイアログの axe・スマホのコメント欄・絶対パスのコピー・書き出しの取り込み先）

## 概要

利用者が、スマホでもコメント欄とリンクで開いた資料を画面全体で確認でき、開いているファイルの絶対パスを 1 回の操作でコピーでき、配る書き出し・資料の書き出しでも取り込み先の本文まで確認できるようになる。
あわせて、起動のコマンドの結合テストの fail・コメントの取り込みのシナリオと規約の食い違い・全体の検索のダイアログの axe の検出を解消する。

## 背景

[Issue #834](https://github.com/shuhei1101/mindstella/issues/834) は、task-planner が次の Sprint の 6 件をまとめた束の親。子ごとの要望と終了の条件は [要件](./要件.mark.md) に並べる。

| Issue | 困っていること |
| --- | --- |
| [#833](https://github.com/shuhei1101/mindstella/issues/833) | [#819](https://github.com/shuhei1101/mindstella/pull/819) で MindStella のセッションの作成にアカウントの設定のフォルダの `.claude.json` の確認が入り、空のフォルダを指定する起動のコマンドの結合テストが develop で fail する |
| [#812](https://github.com/shuhei1101/mindstella/issues/812) | シナリオ『コメントの取り込み』の既存シナリオが AI の返信の直後にスレッドをクローズにしていて、インターフェース定義『スレッドの状態の書き換え』とエージェントフロー `on-comment.yaml` に反する |
| [#829](https://github.com/shuhei1101/mindstella/issues/829) | 全体の検索のダイアログで、option を持たない listbox の `aria-required-children` と、sr-only の見出しの `clipped-text-without-full-text` が axe に検出される（[#827](https://github.com/shuhei1101/mindstella/pull/827) のスコープ外から切り出した） |
| [#823](https://github.com/shuhei1101/mindstella/issues/823) | スマホの表示で、コメント欄がヘッダーを覆わないモーダルで開いて上に空間が空き、コメントのリンクで開いた資料が前面に出ずコメント欄が上に残る |
| [#825](https://github.com/shuhei1101/mindstella/issues/825) | 資料の本文のファイルを Issue や Claude Code に指定するとき、ローカルの絶対パスを手で組み立てている |
| [#830](https://github.com/shuhei1101/mindstella/issues/830) | サーバーを持たない 1 枚の HTML の書き出しでは取り込みのマーカーの取り込み先を取得できず、記載の警告のまま残る（#827 のスコープ外から切り出した） |

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの要望と終了の条件 |
| [プレビュー](./プレビュー.mark.md) | 検索のダイアログの axe（#829）・スマホのコメント欄（#823）・パスのコピーのボタン（#825）・書き出しの取り込み先の描画（#830）の画面の計画書 |
| [サーバー](./サーバー.mark.md) | 起動のコマンドの結合テスト（#833）・絶対パスの返却（#825）・書き出しへの取り込み先の埋め込み（#830）の計画書 |
| [プラグイン](./プラグイン.mark.md) | シナリオ『コメントの取り込み』の規約への追随（#812）の計画書 |
