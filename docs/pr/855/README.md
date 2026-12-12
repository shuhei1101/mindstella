# mdmark#938 の 1 つのオブジェクトの引数に呼び出しを合わせ、mdmark の develop の配布物で描く結合テストを追加する

## 概要

利用者が、今の mdmark の develop の配布物で、プレビューの本文と書き出した HTML を表示できるようになる。プレビューか書き出しを触る作業 PR では、画面の結合テストを mdmark の develop の先頭の配布物で実行し、mdmark の公開関数の引数の変更に気付ける。

## 背景

[Issue #852](https://github.com/shuhei1101/mindstella/issues/852) の要望。[shuhei1101/mdmark#938](https://github.com/shuhei1101/mdmark/pull/938) で mdmark の公開関数の引数が 1 つのオブジェクトに変わった。ワークスペースの設定 `mdmark.version` の既定 `latest` は mdmark の develop の先頭の配布物を読み込むため（[#550](https://github.com/shuhei1101/mindstella/pull/550)・[#591](https://github.com/shuhei1101/mindstella/pull/591)）、前の構造の引数で呼ぶプレビューは全ての本文が「読み込めなかったライブラリ: mdmark」になっている。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [プレビュー](./プレビュー.mark.md) | mdmark の公開関数の呼び出しの修正とビルドした画面の再ビルドの計画書 |
| [サーバー](./サーバー.mark.md) | 読み込む mdmark のバージョンの決め方と、契約の変更に気付く仕組みの計画書 |
