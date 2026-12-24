# 次の Sprint の 8 件の束（mdmark v0.17.1 への追従・カーソルの検査・Storybook の設定の型検査・ストーリーの名前の不一致・画面設計の読み上げ名・部品設計のイベント・SVG の画像の書き出し・公開ドキュメントの敬体）

## 概要

利用者が SVG の画像を持つ資料を書き出しても、画像として表示されるようにし、プレビューの押せる要素のカーソルを統一する。
あわせて、mdmark v0.17.1 の配布物へ追従し、Storybook の設定を型検査の対象に加え、画面設計・部品設計・ストーリーの名前を実装に合わせ、公開ドキュメントの本文を敬体に統一する。

## 背景

束の親 [Issue #1045](https://github.com/shuhei1101/mindstella/issues/1045) の要望で、子 Issue 8 件に対応する。

- [#1019](https://github.com/shuhei1101/mindstella/issues/1019): mdmark v0.17.1 のリリースに伴う追従。v0.17.0 への追従（[#1018](https://github.com/shuhei1101/mindstella/issues/1018)）を統合している
- [#1022](https://github.com/shuhei1101/mindstella/issues/1022): knowledge の規約『Mantine のスタイル』に、押せる要素のカーソルの決まりと検査が追加された
- [#1037](https://github.com/shuhei1101/mindstella/issues/1037): [#1035](https://github.com/shuhei1101/mindstella/pull/1035) の実装で見つかった逸脱。`preview.tsx` の呼び出しの修正漏れが、型検査で検出されなかった
- [#1038](https://github.com/shuhei1101/mindstella/issues/1038): [#1035](https://github.com/shuhei1101/mindstella/pull/1035) のレビューで見つかった逸脱。ストーリーの確認は [#906](https://github.com/shuhei1101/mindstella/pull/906) で追加された
- [#994](https://github.com/shuhei1101/mindstella/issues/994): [#991](https://github.com/shuhei1101/mindstella/pull/991) のレビューで見つかった逸脱
- [#1036](https://github.com/shuhei1101/mindstella/issues/1036): [#1035](https://github.com/shuhei1101/mindstella/pull/1035) のレビューで見つかった逸脱
- [#962](https://github.com/shuhei1101/mindstella/issues/962): [#949](https://github.com/shuhei1101/mindstella/pull/949) の結合テストの作成中に見つかった不具合。mdmark の側は [shuhei1101/mdmark#1003](https://github.com/shuhei1101/mdmark/issues/1003) で修正済み
- [#939](https://github.com/shuhei1101/mindstella/issues/939): [#937](https://github.com/shuhei1101/mindstella/pull/937) のレビューで見つかった逸脱

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | カーソル・型検査・ストーリー・画面設計・部品設計・SVG の書き出しの計画書 |
| [サーバー](./サーバー.mark.md) | mdmark への追従と、配る書き出しの計画書 |
