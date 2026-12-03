# プレビューの画面で axe が検出する skip-link・aria-valid-attr-value・target-size を切り分けて修正する

## 概要

プレビューの画面で axe が出す `skip-link`・`aria-valid-attr-value`・`target-size` を、誤検出か修正の対象かに切り分け、修正の対象を画面設計とアクセシビリティの規約に合わせて修正する。

## 背景

[Issue #785](https://github.com/shuhei1101/mindstella/issues/785) の要望。
[PR #783](https://github.com/shuhei1101/mindstella/pull/783)（束 #782）で [#760](https://github.com/shuhei1101/mindstella/issues/760) の検出を切り分けたときの測定で、#760 の報告に無い axe の検出が出て、#783 のスコープ外に記録した。
経緯は #783 の計画書 [docs/pr/783/プレビュー.mark.md](https://github.com/shuhei1101/mindstella/blob/40b8cf2a/docs/pr/783/%E3%83%97%E3%83%AC%E3%83%93%E3%83%A5%E3%83%BC.mark.md) の「検出の切り分け（#760）」にある。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理 |
| [プレビュー](./プレビュー.mark.md) | プレビューの計画書 |
