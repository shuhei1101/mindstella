// プレビューの外枠のストーリー。設定の画面の上に保存待ちのパネルを開き、保存待ちの編集と保存の応答は MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { delay, http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { PreviewShell } from "@/app/preview-shell";
import { claudeMdTarget } from "@/shared/core/claude-md";
import { WORKSPACE_RULE_TARGET, SETTINGS_TARGET } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";
import { worker } from "@/testing/msw/browser";
import { claudeMdFilesOf, claudeMdHandlers, LOCAL_CLAUDE_MD } from "@/testing/msw/claude-md";
import { InStoryRouter } from "@/testing/story-router";

const CREATED = "2026-12-04T05:00:00+00:00";

/** CLAUDE.local.md の編集（決まりを 1 行追加した本文） */
const WORKSPACE_RULE_EDIT = { id: "E-1", target: WORKSPACE_RULE_TARGET, op: "set", key: "body", value: `${LOCAL_CLAUDE_MD}| 検討事項 | 案は 3 つまでに絞る | - |\n`, before: LOCAL_CLAUDE_MD, created: CREATED };

/** 設定の題名の編集 */
const settingEdit = ({ at, value }: { at: number; value: string }) => ({ id: `E-${String(at + 2)}`, target: SETTINGS_TARGET, op: "setting", key: "summary", value, before: "要件出しのスキル mindmap を設計する", created: CREATED });

/** 記録の項目の決定内容の編集 */
const itemEdit = (at: number) => ({ id: `E-${String(at + 2)}`, target: "D-1", op: "set", key: "answer", value: `決定内容の書き換え ${String(at + 1)}`, before: "決定内容", created: CREATED });

/** 溜めた後に CLAUDE.local.md が書き換わった応答 */
const CHANGED = { id: "E-1", reason: "changed", detail: "保存待ちに溜めた後に CLAUDE.local.md が書き換わりました。", refs: [] };

/** 保存待ちの編集の応答を遅らせる時間。記録の応答（数十ミリ秒）より長くする */
const EDITS_DELAY_MS = 300;

const respond = (items: object[]) => {
  useEditSessionStore.getState().setBlocked([]);
  worker.use(http.get("*/api/edits", () => HttpResponse.json({ items, count: items.length })));
};

const meta = {
  title: "App/PreviewShell/PendingEditsPanel",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  args: { path: "/?tab=settings&panel=pending", screen: PreviewShell },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** CLAUDE.local.md の編集が保存待ちの 1 件として並び、トップバーの件数が 1 になる */
export const WorkspaceRuleStaged: Story = { beforeEach: () => { respond([WORKSPACE_RULE_EDIT]); } };

/** 異常: まとめて保存したが、溜めた後に CLAUDE.local.md が書き換わったため書き込めない */
export const WorkspaceRuleBlocked: Story = {
  beforeEach: () => {
    respond([WORKSPACE_RULE_EDIT]);
    worker.use(http.post("*/api/edits/save", () => HttpResponse.json({ type: "about:blank", title: "Conflict", status: 409, detail: "書き込めません", blocked: [CHANGED] }, { status: 409, headers: { "Content-Type": "application/problem+json" } })));
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "まとめて保存する" }));
    await expect(await canvas.findByText(CHANGED.detail)).toBeInTheDocument();
  },
};

/** 保存待ちの編集の応答が、記録の応答より遅い。応答の順番によらず、URL のとおりパネルを開いた表示になる */
export const EditsDelayed: Story = {
  beforeEach: () => {
    respond([WORKSPACE_RULE_EDIT]);
    worker.use(
      http.get("*/api/edits", async () => {
        await delay(EDITS_DELAY_MS);
        return HttpResponse.json({ items: [WORKSPACE_RULE_EDIT], count: 1 });
      }),
    );
  },
  play: async ({ canvasElement }) => {
    await expect(await within(canvasElement).findByRole("button", { name: "まとめて保存する" })).toBeInTheDocument();
  },
};

/** 長い題名の設定の編集と、CLAUDE.local.md の編集が並ぶ */
export const LongText: Story = { beforeEach: () => { respond([WORKSPACE_RULE_EDIT, settingEdit({ at: 0, value: `要件出しのスキル mindmap を設計し、${"話し合いの記録から資料と検討事項を作る流れを整える".repeat(3)}` })]); } };

/** 記録の項目の編集が多く並び、末尾にCLAUDE.local.md の編集がある */
export const Many: Story = { beforeEach: () => { respond([...Array.from({ length: 20 }, (_, at) => itemEdit(at)), WORKSPACE_RULE_EDIT]); } };

/** 記録の項目の編集が上限を超えて並び、末尾にCLAUDE.local.md の編集がある */
export const OverLimit: Story = { beforeEach: () => { respond([...Array.from({ length: 60 }, (_, at) => itemEdit(at)), WORKSPACE_RULE_EDIT]); } };

/** 保存待ちの編集が無い */
export const Empty: Story = { beforeEach: () => { respond([]); } };

/** 上のフォルダの CLAUDE.md の編集 */
const claudeMdEdit = (id: string) => ({ ...WORKSPACE_RULE_EDIT, id: `E-${id}`, target: claudeMdTarget(id) });

/** CLAUDE.local.md と、上のフォルダ・ユーザーの CLAUDE.md の編集が並ぶ。名前が同じファイルを、直上のフォルダで見分ける */
export const ClaudeMdFilesStaged: Story = { beforeEach: () => { respond([WORKSPACE_RULE_EDIT, claudeMdEdit("video"), claudeMdEdit("user")]); } };

/** 上限を超える: 直上のフォルダの名前が上限（255 バイト）に近い CLAUDE.md の編集 */
export const ClaudeMdFolderOverLimit: Story = {
  beforeEach: () => {
    respond([claudeMdEdit("ancestor-1")]);
    worker.use(...claudeMdHandlers({ files: claudeMdFilesOf({ count: 1, folder: "very-long-folder-name-without-any-breaks-".repeat(6) }) }));
  },
};
