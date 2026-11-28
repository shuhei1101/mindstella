# 配信元 mindstella の検索の対象とメタデータを、project-index の setup の推奨の範囲と付け方に合わせて見直す

## 概要

配信元 mindstella の検索の対象を project-index の setup の推奨の範囲に合わせ、メタデータを今の付け方で見直して、AI が設計書・コード・Markdown を project-index で引けるようにする。

## 背景

[Issue #555](https://github.com/shuhei1101/mindstella/issues/555) の要望。project-index の setup の推奨の範囲（`**/*`）と、仮のメタデータの付け方（ファイルの中身を段階的に参照して付ける）が project-index に入った（[shuhei1101/project-index#101](https://github.com/shuhei1101/project-index/issues/101)・[shuhei1101/project-index#102](https://github.com/shuhei1101/project-index/issues/102)）。この配信元の `documents[]` とメタデータは、それより前の範囲と付け方のまま。

依存の [shuhei1101/project-index#133](https://github.com/shuhei1101/project-index/issues/133)（直下と `docs/` 直下のファイルを管理用の YAML に記載できるようにする）・[#512](https://github.com/shuhei1101/mindstella/issues/512)・[#527](https://github.com/shuhei1101/mindstella/issues/527) は close 済み。配信元の設定の改名と、setup の突き合わせによる管理用の YAML の行の追加・`metadata` の列の欠けの修正は [#736](https://github.com/shuhei1101/mindstella/issues/736)（[#745](https://github.com/shuhei1101/mindstella/pull/745) でマージ済み）が済ませた。

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 要望の整理と、検索の対象に入れる範囲・入れない範囲 |
