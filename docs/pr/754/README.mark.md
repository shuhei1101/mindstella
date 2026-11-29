# 次の Sprint の 3 件の束（書き出しの動画・音声・セッションに毎回守らせる決まり・配信元の設定 dev-docs.yaml の改名）

## 概要

次の Sprint の未着手の 3 件（#589・#734・#747）を 1 つの作業 PR で対応する。

## 背景

[Issue #752](https://github.com/shuhei1101/mindstella/issues/752) は、task-planner が次の Sprint の未着手の行をまとめた束の親。子ごとの要望と終了の条件は [要件](./要件.mark.md) に並べる。

- [#589](https://github.com/shuhei1101/mindstella/issues/589): 資料に埋め込んだ動画・音声（[#519](https://github.com/shuhei1101/mindstella/issues/519) の作業 PR [#587](https://github.com/shuhei1101/mindstella/pull/587)）を、資料を書き出す・配る書き出しの先では再生できない。mdmark@v0.10.0 の `mdmark export` は画像を `data:` URL で埋め、動画・音声を `{名前}_files/` へコピーするが、mindstella の 2 つの書き出しは mdmark の書き出しを呼ばずに HTML を組み立てている
- [#734](https://github.com/shuhei1101/mindstella/issues/734): 長い会話や圧縮の後に、MindStella のセッションがエージェントフロー『コメントの取り込み』の工程（確認を返信で聞かない・話が済んだスレッドを閉じる）を守らなくなる。SessionStart の注入文とコメントが届いたときの入力の文は固定で、利用者が決まりを足せない
- [#747](https://github.com/shuhei1101/mindstella/issues/747): [#736](https://github.com/shuhei1101/mindstella/issues/736)（作業 PR [#745](https://github.com/shuhei1101/mindstella/pull/745)）で直下の配信元の設定を `project-index.yaml` へ改名したが、ワークスペースの `.mindstella/dev-docs.yaml` とプラグインの `agent-flows/dev-docs.yaml` は移し替えの手順が要るためスコープ外にした

## 計画書

| ファイル | 中身 |
| --- | --- |
| [要件](./要件.mark.md) | 子 Issue ごとの要望と終了の条件 |
| [プレビュー](./プレビュー.mark.md) | 資料を書き出す経路の動画・音声の計画書（#589） |
| [サーバー](./サーバー.mark.md) | 配る書き出しの動画・音声（#589）・決まりの読み込みと入力の文（#734）・配信元の設定の改名と移し替え（#747）の計画書 |
| [プラグイン](./プラグイン.mark.md) | SessionStart の注入文の決まりの部品（#734）とエージェントフローの配信元の設定の改名（#747）の計画書 |
