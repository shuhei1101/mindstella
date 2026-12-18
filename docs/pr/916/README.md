# 次の Sprint の 7 件の束（mdmark の旧タグ・npm の取得元・highlight.js の埋め込み・配信設定の改名・起動時の移し替え・詳細パネルの省略と空の見出し・結合テストの時間切れ）

## 概要

プレビューと配る書き出しが、公開された npm の mdmark と highlight.js で本文とコードブロックを描けるようにし、常駐サーバーの起動時の移し替えと配信の設定の改名、詳細パネルの表示と結合テストの不具合を修正する。

## 背景

束の親 [Issue #915](https://github.com/shuhei1101/mindstella/issues/915) の要望で、子 Issue 7 件を対応する。

- [#903](https://github.com/shuhei1101/mindstella/issues/903)・[#902](https://github.com/shuhei1101/mindstella/issues/902): [#900](https://github.com/shuhei1101/mindstella/pull/900) で mdmark の取得元を jsDelivr の npm へ移した。mdmark 側の公開（[shuhei1101/mdmark#950](https://github.com/shuhei1101/mdmark/issues/950)）はパッケージ `@shuhei_nishikawa/mdmark` で済み、develop ビルドのバージョンが `0.15.0-develop.g{短縮 SHA}` で契約と食い違う。設定 `mdmark.version` に mdmark#938 より前のタグを指定すると `mount` の引数が合わず本文を描けない。
- [#895](https://github.com/shuhei1101/mindstella/issues/895): 配る書き出しを開くと、mdmark が highlight.js を jsDelivr から読み込み、ネットにつながらない端末ではコードブロックを色分けできない。
- [#908](https://github.com/shuhei1101/mindstella/issues/908)・[#891](https://github.com/shuhei1101/mindstella/issues/891): 配信の設定を改名したワークスペースの端末の設定の行が改名前を指したまま残る。起動時の移し替えを 1 本のスレッドで順に進めるため、大きいワークスペースのコピーがほかのワークスペースを止める。
- [#911](https://github.com/shuhei1101/mindstella/issues/911)・[#912](https://github.com/shuhei1101/mindstella/issues/912): [#906](https://github.com/shuhei1101/mindstella/pull/906) で見つかった詳細パネルの画面の検出 2 件と、結合テスト 2 件の並列の全件実行での時間切れ。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と変更箇所の由来 |
| [サーバー](./サーバー.mark.md) | サーバーの計画書 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
