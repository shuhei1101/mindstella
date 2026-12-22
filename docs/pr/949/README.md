# 次の Sprint の 5 件の束（設定画面の表のボタンのはみ出し・HTML の本文のリンク・動画と画像の高さの上限・セクションの既定の開閉・本文の状態の保持）

## 概要

利用者がプレビューで、資料の動画と画像を設定した高さで表示し、既定で閉じる指定のセクションを閉じた状態で開き、本文で変えた表・開閉・タブの状態を開き直しても保てるようにする。あわせて、HTML の本文で読み込みの途中に押したリンクの動作と、設定画面の表のボタンのはみ出しを修正する。

## 背景

束の親 [Issue #948](https://github.com/shuhei1101/mindstella/issues/948) の要望で、子 Issue 5 件を対応する。

- [#944](https://github.com/shuhei1101/mindstella/issues/944)・[#945](https://github.com/shuhei1101/mindstella/issues/945): [#923](https://github.com/shuhei1101/mindstella/pull/923) のスコープ外。設定画面の表の操作列の幅が 3 つのボタンに足りず、HTML の本文の枠は `load` の後にのみリンクの押下を受け付ける。
- [#924](https://github.com/shuhei1101/mindstella/issues/924)・[#925](https://github.com/shuhei1101/mindstella/issues/925): 動画の資料を確認した利用者の指摘。動画が画面の高さいっぱいに表示され、`section` のマーカーで閉じる指定をした見出しが開いたまま表示される。
- [#933](https://github.com/shuhei1101/mindstella/issues/933): [shuhei1101/mdmark#974](https://github.com/shuhei1101/mdmark/issues/974)（表の列の幅の保存）の起票時に見つかった、利用側の未対応。mdmark は `documentKey` を指定した文書のみ、読者が変えた状態を保存する。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
