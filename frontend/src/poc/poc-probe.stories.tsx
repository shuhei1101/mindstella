// PoC: #2 のブレークポイントを Storybook で確かめるストーリー
import type { Meta, StoryObj } from "@storybook/react-vite";

import classes from "./probe.module.css";

const Probe = () => (
  <div data-testid="bp" className={classes.bp}>
    ブレークポイントの確認
  </div>
);

const meta = { title: "Poc/Probe", component: Probe } satisfies Meta<typeof Probe>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Breakpoint: Story = {};
