// ローカルルールのペインの画面のストーリー。CLAUDE.md の本文と、mdmark を読み込む途中の表示を描く
import type { Meta, StoryObj } from "@storybook/react-vite";

import { LocalRulePanel } from "@/features/settings/local-rule/local-rule-panel";
import { BodyLoading } from "@/shared/components/body-loading";
import { BodyLoadingSlot } from "@/testing/body-loading-slot";
import { stallLibrary } from "@/testing/stalled-libraries";
import { InStoryRouter } from "@/testing/story-router";

import classes from "./local-rule-panel-screen.stories.module.css";

/** 画面の高さに収めたペイン */
const Panel = () => (
  <div className={classes.box}>
    <LocalRulePanel onClose={() => undefined} />
  </div>
);

/** 本文の位置に読み込み中の表示を差し込んだ、mdmark を読み込む途中のペイン */
const LoadingPanel = () => (
  <BodyLoadingSlot into='aside[aria-label="ローカルルール"] div:has(> p:first-child)' loading={<BodyLoading />}>
    <Panel />
  </BodyLoadingSlot>
);

const meta = {
  title: "Features/Settings/LocalRulePanelScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  args: { path: "/", screen: Panel },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** CLAUDE.md の本文を描いたペイン */
export const Default: Story = {};

/** mdmark を待つ間（1 秒を超えたとき）。説明の下に、詳細パネルの本文と同じ読み込み中の表示を出す */
export const BodyLibraryLoading: Story = { args: { screen: LoadingPanel }, beforeEach: () => stallLibrary("mdmark") };
