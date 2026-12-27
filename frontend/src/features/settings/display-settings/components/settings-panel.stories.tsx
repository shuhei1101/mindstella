// 表示の設定のストーリー（部品設計『表示の設定.tsx』の状態）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";

import { SettingsPanel } from "@/features/settings/display-settings/components/settings-panel";
import { KIND_KEYS } from "@/shared/core/kinds";

import classes from "./settings-panel.stories.module.css";

const meta = {
  title: "Settings/SettingsPanel",
  component: SettingsPanel,
  args: { visibleKinds: [...KIND_KEYS], defaultKinds: [...KIND_KEYS], counts: { decisions: 12, tasks: 8, research: 3, docs: 5, external: 2, "claude-md": 6, terms: 9, notes: 4, logs: 20 }, overrides: [], canSave: true, message: null, storageAvailable: true, minimap: true, bodyView: { fold: true }, onKindsChange: fn(), onTabOrderChange: fn(), onReset: fn(), onSaveDefault: fn(), onClose: fn(), onMinimapChange: fn(), onBodyViewChange: fn(), focusAfterAdd: "auto", pointerCoarse: false, onFocusAfterAddChange: fn(), singleKeyShortcuts: true, onSingleKeyShortcutsChange: fn(), favoritesFirst: true, onFavoritesFirstChange: fn(), favoritesOnly: false, onFavoritesOnlyChange: fn() },
  // パネルの中と同じ見出しの順にするため、パネルの見出し「表示の設定」（h2）の下に配置する
  decorators: [
    (Story) => (
      <section>
        <h2 className={classes.title}>表示の設定</h2>
        <Story />
      </section>
    ),
  ],
} satisfies Meta<typeof SettingsPanel>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 開いた直後（ワークスペースの既定のまま）。「既定に戻す」と「ワークスペースの既定にする」を出さず、そのことを文言で示す */
export const Default: Story = { args: { overrides: [] } };

/** この端末で変えている。上書きを持つ 4 項目を並べて「既定に戻す」を出し、線で区切った下に「ワークスペースの既定にする」を配置する */
export const Overridden: Story = { args: { defaultKinds: ["decisions", "tasks", "research", "docs", "terms", "logs"], overrides: ["表示する種類", "ライト / ダーク", "表の列（調査）", "絞り込み（タスク）"] } };

/** 用語集と会話ログを除外した。「すべて」を途中のマーカーにし、`5/7` を出す */
export const SomeKindsHidden: Story = { args: { visibleKinds: ["decisions", "tasks", "research", "docs", "notes"], overrides: ["表示する種類"] } };

/** 既定にした直後。今の選びが既定と同じになり、ボタンの代わりにそのことと保存した通知を出す */
export const Saved: Story = { args: { visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], defaultKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], overrides: ["表示する種類"], message: {"kind": "ok", "text": "ワークスペースの既定にしました（10/05 14:20）。"} } };

/** 他の人が保存した既定が届いた。上書きを持たない項目に新規の既定が該当し、パネルに通知を残す */
export const DefaultsArrived: Story = { args: { visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], defaultKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], message: {"kind": "info", "text": "ワークスペースの既定が変わりました（10/05 14:22）。"} } };

/** 端末の保存領域に書き込めない。選んだ表示は適用するが、開いている間だけであることを先頭に出す */
export const NoStorage: Story = { args: { storageAvailable: false, visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], overrides: ["表示する種類"] } };

/** 配る書き出し。表示する種類は変えられ、「ワークスペースの既定にする」は出さない */
export const Export: Story = { args: { canSave: false, visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "notes"], overrides: ["表示する種類"] } };

/** 幅 390px。画面の幅いっぱいに出し、行の高さと押せる的は変えない */
export const Narrow: Story = { args: { visibleKinds: ["decisions", "tasks", "research", "docs", "terms", "logs"], overrides: ["表示する種類"] } };

/** 差分のミニマップだけを表示しないにした。「詳細に表示するもの」のチェックを解除し、変えている項目に「差分のミニマップ」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す */
export const MinimapHidden: Story = { args: { minimap: false, overrides: ["差分のミニマップ"] } };

/** 詳細のレビュー中のコメントの並びを古い順にした。変えている項目に「コメントの並び」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す */
export const ReviewOrderOverridden: Story = { args: { overrides: ["コメントの並び"] } };

/** セクションの折りたたみをオフにした。「詳細に表示するもの」のチェックを切り替え、変えている項目に「セクションの折りたたみ」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す */
export const BodyViewOverridden: Story = { args: { bodyView: { fold: false }, overrides: ["セクションの折りたたみ"] } };

/** タッチが主な端末で「レビューに追加した後のフォーカス」が自動。「自動」の下に「この端末では戻しません」を出す */
export const FocusAfterAddCoarse: Story = { args: { focusAfterAdd: "auto", pointerCoarse: true, overrides: [] } };

/** 「レビューに追加した後のフォーカス」を「戻さない」にした。変えている項目に「レビューに追加した後のフォーカス」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す */
export const FocusAfterAddOverridden: Story = { args: { focusAfterAdd: "none", overrides: ["レビューに追加した後のフォーカス"] } };

/** 1 文字のショートカットをオフにした。区画「キーボード」のチェックを解除し、変えている項目に「1 文字のショートカット」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す */
export const SingleKeyShortcutsOff: Story = { args: { singleKeyShortcuts: false, overrides: ["1 文字のショートカット"] } };

/** 「お気に入りを一番上にする」をオフ、「お気に入りだけを表示する」をオンにした。区画「お気に入り」のチェックを切り替え、変えている項目に 2 つの名前と「既定に戻す」を出す */
export const FavoritesOverridden: Story = { args: { favoritesFirst: false, favoritesOnly: true, overrides: ["お気に入りを一番上にする", "お気に入りだけを表示する"] } };

/** タブの並び順を変えた。資料と外部を先頭に並べ、変えている項目に「タブの並び順」と「既定に戻す」を出す */
export const TabOrderOverridden: Story = { args: { tabOrder: ["docs", "external", "claude-md", "decisions", "tasks", "research", "terms", "notes", "logs"], overrides: ["タブの並び順"] } };

/** 資料を表示しない。「外部」の行もチェックを出さず、並びは変えない */
export const DocsHidden: Story = { args: { visibleKinds: ["decisions", "tasks", "research", "terms", "notes", "logs"], overrides: ["表示する種類"] } };

/** 会話ログの行のつまみをつかんで、先頭へドラッグしている */
export const Dragging: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const handle = canvas.getByRole("button", { name: "会話ログの並び順を変更" });
    const box = handle.getBoundingClientRect();
    const top = canvas.getByRole("button", { name: "検討事項の並び順を変更" }).getBoundingClientRect();
    await userEvent.pointer([
      { keys: "[MouseLeft>]", target: handle, coords: { clientX: box.x + 8, clientY: box.y + 8 } },
      { target: handle, coords: { clientX: top.x + 8, clientY: top.y + 8 } },
    ]);
    await expect(canvas.getAllByRole("button", { name: /の並び順を変更$/ })[0]).toBe(handle);
  },
};

/** 資料の行のつまみで ↑ キーを押す。並べ替えを通知し、フォーカスはつまみに残る */
export const MovedByKey: Story = {
  play: async ({ canvasElement, args }) => {
    const canvas = within(canvasElement);
    const handle = canvas.getByRole("button", { name: "資料の並び順を変更" });
    handle.focus();
    await userEvent.keyboard("{ArrowUp}");
    await expect(args.onTabOrderChange).toHaveBeenCalledWith(["docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]);
    await expect(handle).toHaveFocus();
  },
};
