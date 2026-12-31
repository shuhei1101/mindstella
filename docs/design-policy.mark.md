# デザイン方針

mindstella の画面全体に適用するデザインの方向性を定め、画面・部品を設計・変更する際に参照する。

## 採用スタイル

<!-- table: {"kind": "data"} -->

| 項目 | 内容 | 補足 |
| --- | --- | --- |
| スタイル | 開発者ツール × スイス | 規約『デザインスタイル』の組み合わせ |
| 分類 | 業務系 × 表現系 | - |
| 明暗 | 両方 | 既定は端末の設定に従い、トップバーのボタンで切り替える |
| 見本（画面全体） | [docs/mock/styles/shadcn-swiss-cards/](./mock/styles/shadcn-swiss-cards/index.html) | 今の画面の見本は [docs/mock/styles/dev-swiss-cards/](./mock/styles/dev-swiss-cards/index.html) |
| 見本（部品） | なし | Storybook は部品設計で配置する |
| 値の配置場所 | `frontend/src/shared/styles/theme.ts` の Mantine のテーマ（`createTheme` と `cssVariablesResolver`） | 値は見本 [docs/mock/styles/shadcn-swiss-cards/style.css](./mock/styles/shadcn-swiss-cards/style.css) の `===== トークン =====` のまま。画面幅の区切りは `frontend/src/shared/styles/breakpoints.json` |
| 選んだ理由 | ジャンルは開発者ツール（業務・SaaS）。利用者は Claude Code で話し合いを記録した本人で、表と数値を長時間参照する。無彩色の骨格にマーカーの 1 色のみを配置し、見出しと本文の大きさの差で参照する順番を示す | トークンは Mantine の CSS 変数の名前で持つ（knowledge の規約『デザイントークン』） |

<!-- /table -->

## 雰囲気

理知的・静か・手元の道具

## モチーフ・装飾

<!-- table: {"kind": "data"} -->

| モチーフ・装飾 | 使用する場所 | 補足 |
| --- | --- | --- |
| 枝分かれの図形 | トップバーのサイト名の前 | マーカーの色で描く |

<!-- /table -->

## 色の役割

<!-- table: {"kind": "data"} -->

| 役割 | 使用する場所 | トークン | 補足 |
| --- | --- | --- | --- |
| 背景 | 画面の背景 | `--mantine-color-body` | ライトは灰色、ダークは墨色 |
| 面 | タイル・表・詳細パネル | `--mantine-color-default` / `--mantine-color-text` / `--mantine-color-muted` / `--mantine-color-thead` | 背景との明るさの差で区切る |
| 文字 | 本文・補足・控えめな補足 | `--mantine-color-text` / `--mantine-color-dimmed` / `--mantine-color-subtle` | どれも配置する面の上で 4.5:1 以上 |
| 線 | 部品の枠線・入力欄の枠線・表の行の境 | `--mantine-color-default-border` / `--mantine-color-border-soft` | `--mantine-color-border-soft` は `--mantine-color-default-border` を面へ 55% 混ぜた派生 |
| マーカー | 選択中・進み具合・リンク | `--mantine-color-mark` / `--mantine-color-mark-weak` / `--mantine-color-mark-line` | 強い色はこの 1 色のみ。`--mantine-color-mark-weak`・`--mantine-color-mark-line` はマーカーの色を面へ 8%・45% 混ぜた派生 |
| フォーカスの輪 | キーボードのフォーカス | `--mantine-color-mark` | マーカーと同じ色 |
| 主なボタン | 主な操作のボタン・選んでいる表示形式 | `--mantine-primary-color-filled` / `--mantine-primary-color-contrast` | 文字色で塗り、マーカーの色を使用しない |
| 補助のボタン | 初期設定に戻すなどの補助の操作 | `--mantine-color-muted` / `--mantine-color-text` | 面よりわずかに暗い面 |
| 取り消せない操作 | 項目を削除するボタン | `--mantine-color-error`（部品は `color="red"`） | 要見直しの赤と同じ色相 |
| 重ねるメニュー | 表示する列などのメニュー・ポップオーバー | `--mantine-color-popover` / `--mantine-color-text` | 面と同じ色に重ねる面の影 |
| ツールチップ | アイコンのみのボタンの名前と、押せない理由 | `--mantine-color-text` / `--mantine-color-body` | 文字色で塗り、画面の背景の色で文字を描く。ライトは暗い面、ダークは明るい面になる |
| ホバー | 押せるものに乗せた場合・キーボードのフォーカスがある表のセル | `--mantine-color-default-hover` / `--mantine-color-row-hover` | 面のみを変え、全ての画面で同じ値を使用する。`--mantine-color-row-hover` は文字色を面へ 4% 混ぜた派生 |
| 選択中 | 選んだ行・項目 | `--mantine-color-row-selected` | マーカーの色の薄い面（`--mantine-color-mark-weak`）と細い枠線 |
| 状態 | 状態のマーカー（決定済み・未決定・要見直し・保留・未整理・取り下げ） | `--mantine-color-st-done` / `--mantine-color-st-open` / `--mantine-color-st-review` / `--mantine-color-st-hold` / `--mantine-color-st-loose` / `--mantine-color-st-off` | 状態の表示のみに使用し、色に加えて形状でも分ける |
| 失敗 | 回答・意見の本文が空・送信できなかった・サーバーにつながらない場合のマーカーと入力欄の枠線 | `--mantine-color-st-review`（トップバーの上は `--mantine-color-topbar-danger`） | 状態の表示以外で要見直しの赤を使用する例外。文言は赤くせず、色に加えてマーカーのアイコンと文言でも伝える |
| 種類 | 種類の点と種類の切り替え | `--mantine-color-kind-dec` / `--mantine-color-kind-task` / `--mantine-color-kind-res` / `--mantine-color-kind-doc` / `--mantine-color-kind-term` / `--mantine-color-kind-note` / `--mantine-color-kind-log` | 検討事項・タスク・調査・資料は色、用語集は濃い灰・メモは茶・会話ログは薄い灰 |
| トップバー | トップバー | `--mantine-color-topbar-bg` / `--mantine-color-topbar-fg` / `--mantine-color-topbar-fg-2` / `--mantine-color-topbar-line` / `--mantine-color-topbar-hover` | 明暗どちらでも暗いバー |
| 該当した単語 | 検索の強調 | `--mantine-color-hit` | 黄色 |
| 本文の Markdown | 詳細パネル・詳細の全画面・本文の差分の本文と、スレッドの書き込みの本文 | `--mantine-color-text` / `--mantine-color-dimmed` / `--mantine-color-default-border` / `--mantine-color-default` / `--mantine-color-thead` / `--mantine-color-mark` | mdmark の共通スタイルのまま、色の変数（`--mdmark-color-*`）の文字・補足・線・面・表の見出し・リンクに Mantine の変数を指定する。背景は配置された面の色のままにする。ライト / ダークはプレビューのテーマに従い、mdmark の既定の色（ライトのみ）は使用しない |
| 本文の Alert | 本文とスレッドの書き込みの `> [!NOTE]` 等 | `--mdmark-color-callout-*`（`--mantine-color-st-*` を指定する） | 補足・ヒント・重要・警告・注意の種類の色。種類は色に加えて見出しの文言とアイコンでも分け、ダークは明るい値に替える |
| 重ねる面の影 | 詳細パネル・検索・全画面・図の拡大・ポップオーバー | `--mantine-shadow-lg` / `--mantine-shadow-md` | 本文に重ねる面のみに付ける |
| 幕 | 検索・図の拡大・詳細の全画面・左のパネル（絞り込みのドロワー・コメントの一覧・表示の設定・保存待ち）の後ろ | `--mantine-color-scrim` | どれも同じ濃さにし、後ろの画面は透けて見える。左のパネルの幕はトップバーとタブのバーを覆わない |

<!-- /table -->

## 文字の役割

<!-- table: {"kind": "data"} -->

| 役割 | 書体の方向 | 補足 |
| --- | --- | --- |
| 見出し | サンセリフの太字（IBM Plex Sans JP） | 題名は本文の 2.4 倍（`--mantine-h1-font-size`）、大きな数字は 3.1 倍（`--mantine-font-size-xl`） |
| 本文 | サンセリフ（IBM Plex Sans JP） | 14px（`--mantine-font-size-md`）。補足は 13px・12px の 2 段階まで。本文の Markdown も同じ書体・大きさに統一する。英字と和文を 1 つの書体で描く |
| ID・数値 | 等幅（JetBrains Mono） | 桁の位置を合わせる。表の数値の列は右揃えにする。本文のコードも等幅 |
| 読み込み | Google Fonts から読み込む | 端末によらず字形を統一する |

<!-- /table -->

## 形状と奥行き

<!-- table: {"kind": "data"} -->

| 要素 | 区切り方 | 補足 |
| --- | --- | --- |
| タイル | 背景より明るい面のみ。線と影は使用しない | 角丸 4px（`--mantine-radius-sm`） |
| 表 | 行の境を薄い線で区切る | 見出し行と押した列までを留め、留めた列の境のみに影 |
| 部品（ボタン・入力・切り替え） | 1px の線 | 高さは `--mantine-size-control` に統一する。コメントの入力・返信の入力・レビュー中の書き込みの修正の入力では、1 行の入力欄・録音中の波形・並ぶボタンの高さを `--mantine-size-comment-line` に統一する（タッチの端末では 44px） |
| ID のボタン | 1px の線 | 見えている枠線を縦横 `--mantine-size-target-min` 以上にする |
| 詳細パネル・検索 | 面と線、重ねる面には影（`--mantine-shadow-lg` / `--mantine-shadow-md`） | 詳細パネルはどの種類の項目も既定の幅（640px）で開き、ドラッグで変えた幅をそのタブで保つ。検索は背景を暗くして重ねる |
| ツールチップ | 塗った面のみ。線と影は使用しない | 幅は 256px まで。ホバーは 500 ミリ秒待って出し、Tab などのキーで移したフォーカスはすぐに出す |
| 図（本文の mermaid） | 面と線 | ノードの面・線・辺のラベルの背景と文字をトークンから決める |
| 本文の引用・Alert | 引用は面の色のみ、Alert は種類の色の薄い面と細い枠線 | 角丸は mdmark の角丸（`--mdmark-radius`）を `--mantine-radius-sm` に統一する |
| フォーカス | マーカーの色の 2px の輪 | ホバー（面の色）・選択中（マーカーの色の薄い面）と見分ける |

<!-- /table -->

## Mantine の既定から変える値

<!-- table: {"kind": "data"} -->

| 値 | 既定から変える値 | 理由 |
| --- | --- | --- |
| 画面幅の区切り（`breakpoints`） | `2xs` 361px・`xs` 390px・`sm` 481px・`md` 721px・`lg` 901px・`xl` 1101px・`2xl` 1441px（em で持つ） | 今の画面の区切りのまま見た目を変えない |
| 文字の大きさ（`fontSizes`） | `xs` 12px・`sm` 13px・`md` 14px・`lg` 15px・`xl` 44px | 本文 14px と補足の 2 段階を保つ |
| 角丸（`radius`・`defaultRadius`） | 全て 4px、既定は `sm` | 部品の角丸を 1 つに統一する |
| 書体（`fontFamily`・`fontFamilyMonospace`） | IBM Plex Sans JP・JetBrains Mono | `## 文字の役割` |
| 主な色（`primaryColor`） | 文字色の無彩色（ライトは `#18181b`、ダークは `#ededef` で塗る） | マーカーの色を主なボタンに使用しない |
| 取り消せない操作の色（`colors.red`） | ライトは `#b91c1c`、ダークは `#f87171` で塗る | 要見直しの赤と同じ色相 |

<!-- /table -->

## 横幅

全ての画面と部品に適用する。
画面設計・部品設計の補足には、その画面のみの例外と、確認する場面を記載する。

- ページ・パネル・ペイン・カード・本文の区画のうち、flex・grid の子は `min-width: 0` にし、中身の幅に引っ張られないようにする
- 横スクロールは、mdmark の表・コードブロックの中でのみ発生させる。`document.documentElement.scrollWidth` は、表示の幅を超えない
- 記録・入力から取得する文字は、区画の幅で折り返す（`overflow-wrap: anywhere`）
- 札・マーカー・アイコンのボタンは、折り返さず縮めない（`white-space: nowrap`・`flex: none`）

## カーソル

押せる要素のカーソルは、テーマの `cursorType: "pointer"` に統一する。

<!-- table: {"kind": "data"} -->

| 対象 | 指定 |
| --- | --- |
| Mantine の部品 | テーマの `cursorType` に従う |
| Mantine に無いボタン・リンク・`role` を持つ押せる要素（`.ts` が DOM で作る要素を含む） | `cursor: var(--mantine-cursor-type)` |
| ラジオボタン・チェックボックスを持つ `label` と、その中の `input` | `cursor: var(--mantine-cursor-type)` |
| Mantine に無い `select` と、値を動かす `input type="range"` | `cursor: var(--mantine-cursor-type)` |
| 上の要素が押せない間（`disabled`・`aria-disabled`） | `cursor: default`。`not-allowed`・`progress` を指定済みの要素は変更しない |
| 並べ替え・幅の変更・図の移動 | 操作に合わせた値（`grab`・`grabbing`・`col-resize` など） |
| 入力欄に付ける `label`・パネルの外側を覆う要素 | 指定しない |
| 埋め込んだ HTML の文書に適用するスタイル | `cursor: pointer`（テーマの CSS 変数を参照できない） |

<!-- /table -->

CSS の指定漏れは lint で検出できないため、結合テストで計算後の `cursor` を確認する。

## 動き

<!-- table: {"kind": "data"} -->

| 場所 | 動き | 補足 |
| --- | --- | --- |
| 詳細パネル | ゆっくりすべり込む | 本文の右の余白は開閉と同時に切り替え、パネルのみを動かす |
| 詳細の見出しのタイトル | 本文をスクロールして本文の先頭のタイトルが隠れると 0.15 秒で薄く現れ、先頭へ戻すと薄く消える | 利用者のスクロールでのみ動く |
| セッションの状態のアイコン | 作業中の間、輪が 1.5 秒で 1 周する | 処理が進んでいることを示す。ほかの状態では動かない |

<!-- /table -->

動きを減らす設定では、全て止める。

## 使用しないもの

<!-- table: {"kind": "data"} -->

| 使用しないもの | 理由 | 補足 |
| --- | --- | --- |
| マーカーの色以外の強い色 | マーカーが目立たなくなる | 状態と種類の色は表示にのみ使用する。本文の Alert の種類の色は本文の中のみ |
| タイルの影 | 奥行きを面の色の差のみで表す | 本文に重ねる面の影（`## 形状と奥行き`）とは別 |
| 光る影・文字のグラデーション・左端のみの太い色線 | 装飾が情報より目立つ | - |
| 画面を開いた際に自動で動くアニメーション | 繰り返し参照する画面で、注意が情報からそれる | 処理が進んでいる間の表示（`## 動き` のセッションの状態のアイコン・読み込み中のマーカー）は除く |
| 絵文字のアイコン | 線のアイコン 1 セットで統一する | - |

<!-- /table -->
