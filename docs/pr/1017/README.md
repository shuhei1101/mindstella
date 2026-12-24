# 現在の Sprint の 4 件の束（再起動の反映作業でのプラグインの更新・差分の表示での見出しのリンク・再読み込み後の修正の入力の録音・ボードの高さの指定 fill）

## 概要

常駐サーバーを再起動する反映作業がプラグインの更新から再起動まで進むようにする。
プレビューの利用者が、差分の表示で本文のリンクから見出しへ移れ、再読み込みの後に修正の入力の録音を続けて扱えるようにする。
ボードの高さを収める CSS は、mdmark の指定 `fill` へ付け替える。

## 背景

束の親 [Issue #1016](https://github.com/shuhei1101/mindstella/issues/1016) の要望で、子 Issue 4 件に対応する。

- [#1012](https://github.com/shuhei1101/mindstella/issues/1012): [#1006](https://github.com/shuhei1101/mindstella/pull/1006) のマージの後、インストールしたプラグインが更新されておらず、反映作業「常駐サーバーの再起動」が前提確認で止まった。更新のコマンドは `index.yaml` の `説明` にのみある
- [#1009](https://github.com/shuhei1101/mindstella/issues/1009): [#1008](https://github.com/shuhei1101/mindstella/pull/1008) のレビューで見つかった、差分の表示の間に本文のリンクが動作しない不具合
- [#1011](https://github.com/shuhei1101/mindstella/issues/1011): [#1006](https://github.com/shuhei1101/mindstella/pull/1006) の結合テストの作成中に見つかった不具合。録音を戻す処理は [#778](https://github.com/shuhei1101/mindstella/pull/778) で追加した
- [#998](https://github.com/shuhei1101/mindstella/issues/998): [#951](https://github.com/shuhei1101/mindstella/pull/951) で追加した、mdmark の内部の class 名に依存する CSS の解消。指定 `fill` は [shuhei1101/mdmark#1008](https://github.com/shuhei1101/mdmark/pull/1008) で追加された

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | 再起動の反映作業の共通処理と、受け付ける mdmark のタグの計画書 |
| [プレビュー](./プレビュー.mark.md) | 見出しのリンク・修正の入力の録音・ボードの高さの計画書 |
