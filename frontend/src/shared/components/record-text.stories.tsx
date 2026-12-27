// 記録の文字の部品のストーリー（モック）
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { fn, userEvent } from "storybook/test";

import { RecordText, type RecordTextProps } from "@/shared/components/record-text";
import type { LookupRecordId, RecordIdTarget } from "@/shared/core/record-ids";

import classes from "./record-text.stories.module.css";

/** 見本の記録にある項目・スレッド。D-99 は記録に無い */
const TARGETS: Record<string, RecordIdTarget> = {
  "D-1": { id: "D-1", kind: "item", title: "保存先の決め方", kindLabel: "検討事項", status: "未決定" },
  "D-2": { id: "D-2", kind: "item", title: "D-1 の見直し", kindLabel: "検討事項", status: "決定済み" },
  "TH-1": { id: "TH-1", kind: "thread", title: "保存先の候補", kindLabel: "スレッド", status: "オープン" },
};

const lookup: LookupRecordId = (id) => TARGETS[id] ?? null;

/** 見出しのタイトルに描き、押して開いた ID を下に並べて出す（指で押したストーリーで、1 回で開いたかを確認する） */
const OpenedIds = (args: RecordTextProps) => {
  const [opened, setOpened] = useState<string[]>([]);
  return (
    <>
      <h2 className={classes.title}>
        <RecordText
          {...args}
          onOpen={(id) => {
            args.onOpen?.(id);
            setOpened((ids) => [...ids, id]);
          }}
        />
      </h2>
      <output data-part="opened">{opened.join(",")}</output>
    </>
  );
};

const meta = {
  title: "Shared/RecordText",
  component: RecordText,
  args: { text: "D-1 の比較（TH-1 の続き、D-99 は除く）", mode: "link", lookup, onOpen: fn() },
} satisfies Meta<typeof RecordText>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 詳細パネルの見出しのタイトル。記録にある D-1・TH-1 をリンクにし、記録に無い D-99 は文字のまま */
export const HeadingLinks: Story = {
  render: (args) => (
    <h2 className={classes.title}>
      <RecordText {...args} />
    </h2>
  ),
};

/** 詳細パネルの「関連する項目」の行。ID のボタンの外側のタイトルの中の D-1 をリンクにする */
export const RelatedTitleLinks: Story = {
  args: { text: "D-1 の見直し" },
  render: (args) => (
    <ul className={classes.list}>
      <li className={classes.item}>
        <button type="button" className={classes.button}>
          D-2
        </button>
        <span className={classes.label}>
          <RecordText {...args} />
        </span>
      </li>
    </ul>
  ),
};

/** 項目のカードのタイトルのボタンの中。ID はリンクにせず点線の下線のマーカーにし、ボタンの `aria-describedby` で ID の項目を読み上げる。カードの中にフォーカスできる要素は増えない */
export const CardTitleMarkers: Story = {
  args: { text: "D-1 の比較（D-99 は除く）", mode: "marker", descriptionId: "card-a1-ids" },
  render: (args) => (
    <div className={classes.box}>
      <button type="button" aria-describedby="card-a1-ids" className={classes.button2}>
        <RecordText {...args} />
      </button>
      <span className={classes.label2}>A-1</span>
    </div>
  ),
};

/** タスクのカードの進める検討事項の行。カード全体を押すと開くため、タイトルの中の D-1 はマーカーにする */
export const CardLinkRowMarkers: Story = {
  args: { text: "D-1 の見直し", mode: "marker", descriptionId: "card-t1-for" },
  render: (args) => (
    <div className={classes.box}>
      <button type="button" aria-describedby="card-t1-for" className={classes.button2}>
        保存先を決める
      </button>
      <span className={classes.label3}>
        <span className={classes.label4}>D-2</span> <RecordText {...args} />
      </span>
    </div>
  ),
};

/** 全体の検索の結果の行（`option`）。中にフォーカスできる要素を配置せず、マーカーにする */
export const SearchResultMarkers: Story = {
  args: { text: "D-1 の比較（D-99 は除く）", mode: "marker", descriptionId: "result-a1-ids" },
  render: (args) => (
    <div role="listbox" aria-label="検索の結果" className={classes.box2}>
      <div role="option" aria-selected="true" aria-describedby="result-a1-ids" tabIndex={-1} className={classes.box3}>
        <span className={classes.label5}>A-1</span>
        <span className={classes.label}>
          <RecordText {...args} />
        </span>
      </div>
    </div>
  ),
};

/** ID を持たないタイトル。文字をそのまま描く */
export const NoIds: Story = {
  args: { text: "保存先の比較" },
  render: (args) => (
    <h2 className={classes.title}>
      <RecordText {...args} />
    </h2>
  ),
};

/** 長いタイトル（幅 240px）。タイトルの文字は折り返し、枠の外へはみ出さない */
export const LongTitle: Story = {
  args: { text: "D-1 と TH-1 で話した保存先の候補を、運用の手間・費用・書き込みの速さで比べ直し、D-2 の見直しの結論を反映した資料（D-99 は対象外）" },
  render: (args) => (
    <h2 className={classes.title2}>
      <RecordText {...args} />
    </h2>
  ),
};

/** 見出しのタイトルの D-1 のリンクに乗せた。D-1 のタイトルと ID・「検討事項」・状態のツールチップを出す */
export const LinkHover: Story = {
  ...HeadingLinks,
  play: async ({ canvasElement }) => {
    const link = canvasElement.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (link !== null) await userEvent.hover(link);
  },
};

/** 見出しのタイトルの D-1 のリンクに Tab でフォーカスし、ポインターを乗せて離した。D-1 のツールチップが残り、フォーカスもリンクに残る */
export const LinkFocusPointerLeft: Story = {
  ...HeadingLinks,
  play: async ({ canvasElement }) => {
    await userEvent.tab();
    const link = canvasElement.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (link === null) return;
    await userEvent.hover(link);
    await userEvent.unhover(link);
  },
};

/** 指で見出しのタイトルの D-1 のリンクを押した。ツールチップを出さず、1 回で onOpen("D-1") を呼ぶ */
export const TouchLinkTap: Story = {
  args: { text: "D-1 の比較（TH-1 の続き、D-99 は除く）", mode: "link" },
  render: (args) => <OpenedIds {...args} />,
  play: async ({ canvasElement }) => {
    const link = canvasElement.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (link !== null) await userEvent.pointer([{ keys: "[TouchA]", target: link }]);
  },
};

/** カードのタイトルの D-1 のマーカーに乗せた。D-1 のタイトルと状態のツールチップを出し、押すとカードを開く操作は変わらない */
export const MarkerHover: Story = {
  ...CardTitleMarkers,
  play: async ({ canvasElement }) => {
    const marker = canvasElement.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (marker !== null) await userEvent.hover(marker);
  },
};

/** カードのタイトルのボタンに Tab でフォーカスした。行の中の ID のツールチップを出し、ボタンの aria-describedby で D-1 の説明を読み上げる */
export const MarkerRowFocus: Story = {
  ...CardTitleMarkers,
  play: async () => {
    await userEvent.tab();
  },
};

/** カードのタイトルのボタンに Tab でフォーカスし、2 件目の TH-1 のマーカーにポインターを乗せて離した。始めの D-1 のツールチップが、差し替わらずに残る */
export const MarkerRowFocusOtherIdHovered: Story = {
  ...CardTitleMarkers,
  args: { text: "D-1 の比較（TH-1 の続き）", mode: "marker", descriptionId: "card-a1-ids" },
  play: async ({ canvasElement }) => {
    await userEvent.tab();
    const other = canvasElement.querySelector<HTMLElement>('[data-record-id="TH-1"]');
    if (other === null) return;
    await userEvent.hover(other);
    await userEvent.unhover(other);
  },
};

/** カードのタイトルのボタンに Tab でフォーカスし、Esc を押した。ID のツールチップのみが消え、フォーカスはボタンに残る */
export const MarkerRowEscape: Story = {
  ...CardTitleMarkers,
  play: async () => {
    await userEvent.tab();
    await userEvent.keyboard("{Escape}");
  },
};

/** スレッドの行のボタンの中。D-1 は点線の下線のマーカーのままで、乗せてもボタンにフォーカスしてもツールチップを出さない。ボタンの aria-describedby の説明は残る */
export const MarkerNoTooltip: Story = {
  args: { text: "D-1 の決め方（TH-1 の続き）", mode: "marker", descriptionId: "thread-th2-ids", tooltip: false },
  render: (args) => (
    <div className={classes.box}>
      <button type="button" aria-describedby="thread-th2-ids" className={classes.button2}>
        <RecordText {...args} />
      </button>
    </div>
  ),
  play: async ({ canvasElement }) => {
    const marker = canvasElement.querySelector<HTMLElement>('[data-record-id="D-1"]');
    if (marker !== null) await userEvent.hover(marker);
    await userEvent.tab();
  },
};
