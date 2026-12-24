// 検討事項の案のカードのストーリー。利用者が案を選ぶ操作（選ぶ前・選んだ後・送信済み・差分の表示の間・決定済み）を描く
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { fn } from "storybook/test";

import { OptionList, type OptionChoice } from "@/features/detail/detail-panel/components/option-list";
import type { Option } from "@/shared/core/records";

import classes from "./option-list.stories.module.css";

const OPTION_A: Option = { key: "A", content: "セルの番地で指す", pros: "書き方が短い", cons: "行を足すと参照が壊れる" };
const OPTION_B: Option = { key: "B", content: "列の名前で指す", pros: "行を足しても参照が壊れない", cons: "名前を付ける手間がかかる", recommended: true, reason: "参照は壊れず、計算式は読める名前で記載できるため" };
const OPTIONS: Option[] = [OPTION_A, OPTION_B];

/** 選ぶ・選び直す・取り消すを操作できる入れ物 */
const Interactive = ({ initial, options = OPTIONS, previous = null, choosableKeys }: { initial: OptionChoice | null; options?: Option[]; previous?: Option[] | null; choosableKeys?: ReadonlySet<string> }) => {
  const [choice, setChoice] = useState<OptionChoice | null>(initial);
  return (
    <div className={classes.box}>
      <OptionList options={options} previous={previous} choice={choice} onChoose={setChoice} onCancelChoice={() => { setChoice(null); }} {...(choosableKeys === undefined ? {} : { choosableKeys })} />
    </div>
  );
};

const meta = {
  title: "Features/Detail/OptionList",
  component: OptionList,
  args: { options: OPTIONS, previous: null, onChoose: fn(), onCancelChoice: fn() },
} satisfies Meta<typeof OptionList>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 未決定で、まだ選んでいない。どの案のカードの右上にも「選択」のトグルを出す */
export const NotChosen: Story = { render: () => <Interactive initial={null} /> };

/** 案 B を選んだ（送信前）。トグルを押した状態にし、カードを破線の枠線で囲む。カードの高さは選ぶ前と同じ */
export const Chosen: Story = { render: () => <Interactive initial={{ key: "B" }} /> };

/** 案 B を送信済み（記録の利用者の選択）。カードを実線の枠線で囲み、トグルは取り消せない。ほかの案は選び直せる */
export const Sent: Story = { render: () => <Interactive initial={{ key: "B", sent: true }} /> };

/** 長い案の中身。「選択」のトグルは右上に留まり、中身だけが折り返す */
export const LongText: Story = {
  render: () => <Interactive initial={{ key: "A" }} options={[{ ...OPTION_A, content: "セルの番地で指す。行や列を足したときに参照を自動で書き換える仕組みを持たないため、表の形を変えた後は全ての計算式を点検で確かめ直す必要がある" }, OPTION_B]} />,
};

/** 案が多い */
export const Many: Story = {
  render: () => <Interactive initial={{ key: "C" }} options={[...OPTIONS, { key: "C", content: "名前付きの範囲で指す" }, { key: "D", content: "表ごとに ID の列を持たせて指す" }, { key: "E", content: "計算式を使わずに手で値を書く" }]} />,
};

/** 差分の表示の間で、今も未決定。前の値と今の値を並べたまま、案のカードの右上に「選択」のトグルを出し、選べる */
export const InDiff: Story = {
  render: () => <Interactive initial={null} previous={[OPTION_A, { ...OPTION_B, content: "列の見出しで指す", recommended: false }]} />,
};

/** 差分の表示の間で、比べている時点の後に案 B を削除した。今の案にある A にだけ「選択」のトグルを出し、今は無い B は選べない */
export const InDiffRemovedLater: Story = {
  render: () => <Interactive initial={null} previous={[OPTION_A, { ...OPTION_B, content: "列の見出しで指す", recommended: false }]} choosableKeys={new Set(["A"])} />,
};

/** 決定済み（AI が採用した）。選ぶ操作を出さない */
export const Decided: Story = {
  render: () => (
    <div className={classes.box}>
      <OptionList options={[{ ...OPTION_A, adopted: false }, { ...OPTION_B, adopted: true }]} previous={null} decided />
    </div>
  ),
};

/** 未決定で、どの案の採用も偽。「不採用」のバッジを出さず、「選択」のトグルを出す */
export const NotDecidedRejected: Story = { render: () => <Interactive initial={null} options={OPTIONS.map((option) => ({ ...option, adopted: false }))} /> };

/** 差分の表示の間で、未決定から決定済みに変わり、案 B を採用した。前の値はバッジなし、今の値は案 A が「不採用」・案 B が「採用」 */
export const InDiffDecided: Story = {
  render: () => (
    <div className={classes.box}>
      <OptionList options={[{ ...OPTION_A, adopted: false }, { ...OPTION_B, adopted: true }]} previous={OPTIONS.map((option) => ({ ...option, adopted: false }))} decided previousDecided={false} />
    </div>
  ),
};

/** 幅 390px。トグルの押せる領域を保ったまま中身を折り返す */
export const Narrow: Story = {
  render: () => <Interactive initial={{ key: "B" }} />,
  parameters: { viewport: { options: { narrow: { name: "幅 390px", styles: { width: "390px", height: "844px" } } } } },
  globals: { viewport: { value: "narrow", isRotated: false } },
};
