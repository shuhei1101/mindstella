// 線のアイコンの一覧のストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";

import { Icon, ICONS, type IconName } from "@/shared/components/icon";

import classes from "./icon.stories.module.css";

const NAMES = Object.keys(ICONS) as IconName[];

const IconList = () => (
  <ul className={classes.list}>
    {NAMES.map((name) => (
      <li key={name} className={classes.item}>
        <Icon name={name} />
        <Icon name={name} className={classes.large} />
        <code>{name}</code>
      </li>
    ))}
  </ul>
);

const meta = { title: "Shared/Icon", component: IconList } satisfies Meta<typeof IconList>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 全てのアイコンを、画面で使用する 16px と、線を確認する 32px で並べる */
export const All: Story = {};
