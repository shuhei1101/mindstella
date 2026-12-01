# 次の Sprint の 7 件の束（配信元の設定の改名・表の列の幅の axe・起動し直しの後の公開・資料を開く重さ・コメントの単語・反映作業の時期・React 移行の機能の抜け）

## 概要

次の Sprint の未着手の 7 件（#736・#714・#600・#627・#641・#652・#683）を 1 つの作業 PR で対応する。

## 背景

[Issue #744](https://github.com/shuhei1101/mindstella/issues/744) は、task-planner が次の Sprint の未着手の行をまとめた束の親。子ごとの要望と終了の条件は [要件](./要件.mark.md) に並べる。

- [#736](https://github.com/shuhei1101/mindstella/issues/736): 直下の配信元の設定が旧名の `dev-docs.yaml` のまま。AI Monitor の反映作業『配信元の設定の project-index への移行』（[shuhei1101/ai-monitor#3696](https://github.com/shuhei1101/ai-monitor/pull/3696)）をこのリポジトリで実行する
- [#714](https://github.com/shuhei1101/mindstella/issues/714): Storybook の `MdmarkTable` で、mdmark が描く列の幅のつまみに axe の `aria-valid-attr-value`（critical）が出る
- [#600](https://github.com/shuhei1101/mindstella/issues/600): 常駐サーバーを起動し直した後に、配信していた画面の外部への公開が外れたままになる
- [#627](https://github.com/shuhei1101/mindstella/issues/627): 記録の多いワークスペースで、リンクから資料を開く・切り替える操作に数秒〜十数秒かかる（原因の mdmark 側は [shuhei1101/mdmark#725](https://github.com/shuhei1101/mdmark/issues/725) で close 済み）
- [#641](https://github.com/shuhei1101/mindstella/issues/641): コードのコメント・docstring の単語が knowledge の対応表に合っていない（[#337](https://github.com/shuhei1101/mindstella/issues/337) の残り）
- [#652](https://github.com/shuhei1101/mindstella/issues/652): [#642](https://github.com/shuhei1101/mindstella/pull/642) の配信のフックの呼び方の変更が反映作業より先に有効になり、shuhdev-gateway の公開が黙って解除された
- [#683](https://github.com/shuhei1101/mindstella/issues/683): プレビューを React へ置き換えた（[#371](https://github.com/shuhei1101/mindstella/issues/371)）ときに抜けた操作が、[#669](https://github.com/shuhei1101/mindstella/issues/669) のほかにもある可能性がある

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの要望と終了の条件 |
| [サーバー](./サーバー.mark.md) | 常駐サーバーの起動し直しの後の公開・配信のフックの失敗・Python のコメントの単語の計画書 |
| [プレビュー](./プレビュー.mark.md) | 列の幅のつまみの axe・資料を開く重さ・React 移行の機能の抜け・TypeScript のコメントの単語の計画書 |
