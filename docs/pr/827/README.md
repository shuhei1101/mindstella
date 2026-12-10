# プレビューで取り込みのマーカーを描画し、検索の欄の日本語の変換・右側の目次の位置・ファイルツリー・変更のマーカーつきの折りたたみを修正し、本物の claude-balancer で取り込みを確認する

## 概要

利用者が、プレビューで取り込みのマーカーでつないだ資料を参照でき、検索の欄で日本語を変換して入力でき、右側の目次・ファイルツリー・変更のマーカーつきの資料の折りたたみを期待どおりに使用できるようになる。
あわせて、CLAUDE.md の外部のファイルの取り込みを本物の claude-balancer で承認のダイアログなしに起動できることを確認する。

## 背景

[Issue #826](https://github.com/shuhei1101/mindstella/issues/826)（次の Sprint の 6 件の束）の要望。

- [#817](https://github.com/shuhei1101/mindstella/issues/817): aituber の動画作成で資料を取り込み（include）でつなぐ構成に切り替えるが、プレビューは mdmark の `mount` に `includes` を指定せず、取り込みのマーカーが「取り込み先が見つかりません」の記載の警告になる（優先して対応する依頼）
- [#816](https://github.com/shuhei1101/mindstella/issues/816): 検索の欄に日本語を入力すると、1 文字ごとに変換中の文字が確定されて漢字に変換できない
- [#818](https://github.com/shuhei1101/mindstella/issues/818): 詳細パネルの本文の右側の目次が本文の列の外部の縦の中ほどに浮き、その場所のボタンへのクリックを目次が受ける
- [#824](https://github.com/shuhei1101/mindstella/issues/824): `renderDiagrams` が `data-source` を持つ要素を全て Mermaid で描き、mdmark のファイルツリーが「この図は表示できませんでした」になる
- [#822](https://github.com/shuhei1101/mindstella/issues/822): 変更のマーカーつきで表示する間は折りたたみを止めるため、毎ターン更新される長い資料ほど折りたためない
- [#821](https://github.com/shuhei1101/mindstella/issues/821): [#819](https://github.com/shuhei1101/mindstella/pull/819) の CLAUDE.md の取り込みの行は Mock の claude-balancer でしか確認していない

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの要件と終了の条件 |
| [プレビュー](./プレビュー.mark.md) | 取り込みの描画・検索の欄の変換・右側の目次・Mermaid で描く要素・変更のマーカーつきの折りたたみの計画書 |
| [サーバー](./サーバー.mark.md) | 取り込み先の本文を返却するワークスペースのテキストの取得の計画書 |
| [反映作業](./反映作業/index.yaml) | 本物の claude-balancer での取り込みの確認と、動画の資料の取り込みへの置き換え |
