// 設定の画面のストーリー。MindStella のセッションの状態と再起動の応答は MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { WorkspaceSettingsScreen } from "@/features/settings/workspace-settings/workspace-settings-screen";
import { worker } from "@/testing/msw/browser";
import { RECORDS } from "@/testing/msw/handlers";
import { failLibrary, stallLibrary } from "@/testing/stalled-libraries";
import { clickWhenEnabled } from "@/testing/story-actions";
import { InStoryRouter } from "@/testing/story-router";

/** 記録を読み込むまで何も描かない画面を、ルーターの中で描く要素にする */
const Screen = () => <WorkspaceSettingsScreen />;

/** 画面の MindStella のセッションの状態の応答 */
type SessionReply = { status: string; account: string | null; specified_account: string | null; last_error?: string | null };

const RUNNING: SessionReply = { status: "running", account: "~/.claude-mindstella", specified_account: null };

/** 切り替え先のアカウントの入力の例 */
const TARGET = "~/.claude-account-b";

/** 長い・上限を超える場面の、切れ目の無いアカウントのパス */
const LONG_ACCOUNT = `~/.config/claude-accounts/${"weekly-quota-rotation-account-for-mindstella-".repeat(3)}b`;
const OVER_ACCOUNT = `/home/very-long-user-name/${"nested-folder-without-any-breaks-".repeat(8)}claude-config`;

/** 見つからないアカウントの応答 */
const notFound = (account: string) => () =>
  HttpResponse.json(
    { type: "about:blank", title: "Unprocessable Content", status: 422, detail: `アカウントが見つかりません: ${account}`, stage: "account" },
    { status: 422, headers: { "Content-Type": "application/problem+json" } },
  );

const accepted = () => HttpResponse.json({ status: "restarting", warnings: [] }, { status: 202 });

/** 関連する場所を n 件と、圧縮の後に注入する文書のパスを持つ記録 */
const recordsWithLinks = ({ count, title, compactDocs = [] }: { count: number; title: string; compactDocs?: string[] }) => ({
  ...RECORDS,
  settings: { ...RECORDS.settings, links: Array.from({ length: count }, (_, at) => ({ title: `${title}${String(at + 1)}`, url: `https://example.test/${String(at + 1)}` })), compact_docs: compactDocs },
});

/** 圧縮の後に注入する文書のパスを n 件 */
const compactPaths = ({ count, folder = "docs" }: { count: number; folder?: string }) => Array.from({ length: count }, (_, at) => `${folder}/M${String(at + 1)}.md`);

/** 切れ目の無い長いパス（長い・上限を超える場面） */
const LONG_PATH = `docs/${"progress-guide-for-requirement-discussion-".repeat(3)}final.md`;
const OVER_PATH = `docs/${"nested-folder-without-any-breaks-".repeat(8)}compact-reread.md`;

type RespondOptions = { session?: SessionReply; restart?: () => Response; records?: object };

const respond = ({ session = RUNNING, restart = accepted, records = RECORDS }: RespondOptions = {}) => {
  worker.use(
    http.get("*/api/records", () => HttpResponse.json(records)),
    http.get("*/api/session", () => HttpResponse.json({ last_error: null, waiting: 0, warnings: [], background_tasks: [], session_crons: [], unidentified: false, ...session })),
    http.post("*/api/session/restart", restart),
  );
};

/** 関連する場所の表の 1 行目のセルに、表示名・URL の入力欄と削除のボタンがある */
const expectLinkCells = async (canvasElement: HTMLElement) => {
  const canvas = within(canvasElement);
  await expect(await canvas.findByLabelText("1 行目の表示名")).toBeVisible();
  await expect(canvas.getByLabelText("1 行目のURL")).toBeVisible();
  await expect(canvas.getAllByRole("button", { name: "1 行目を削除" })[0]).toBeVisible();
};

/** 「アカウント切り替え」を開き、切り替え先のアカウントを入力する */
const openAndType = async ({ canvasElement, account }: { canvasElement: HTMLElement; account: string }) => {
  const canvas = within(canvasElement);
  await clickWhenEnabled({ canvasElement, name: "アカウント切り替え" });
  await userEvent.type(await canvas.findByRole("textbox", { name: "切り替え先のアカウント" }), account);
  return canvas;
};

const meta = {
  title: "Features/Settings/WorkspaceSettingsScreen",
  component: InStoryRouter,
  parameters: { layout: "fullscreen" },
  args: { path: "/?tab=settings", screen: Screen },
} satisfies Meta<typeof InStoryRouter>;

export default meta;

type Story = StoryObj<typeof meta>;

/** 圧縮の後に注入する文書を 2 件持つ。「会話の圧縮」のまとまりに、パスの入力欄と上へ移動・削除のボタンを持つ表を出す */
export const CompactDocs: Story = { beforeEach: () => { respond({ records: recordsWithLinks({ count: 2, title: "関連する場所", compactDocs: ["docs/M1.md", "docs/M2.md"] }) }); } };

/** 圧縮の後に注入する文書の行を追加した。空の行は溜めず、パスを入れて離れたときに並びの末尾へ溜める */
export const CompactDocsAdding: Story = {
  beforeEach: () => { respond({ records: recordsWithLinks({ count: 2, title: "関連する場所", compactDocs: ["docs/M1.md", "docs/M2.md"] }) }); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "文書を追加" }));
    await expect(await canvas.findByLabelText("3 行目のパス")).toHaveValue("");
  },
};

/** claude-balancer が選んだアカウントで起動中。使用中のアカウントと「アカウント切り替え」「新規の会話で再起動」を出す */
export const Default: Story = { beforeEach: () => { respond(); } };

/** 指定したアカウントで起動中 */
export const SpecifiedAccount: Story = { beforeEach: () => { respond({ session: { ...RUNNING, specified_account: "~/.claude-mindstella" } }); } };

/** 「アカウント切り替え」を開き、切り替え先を入力した。会話は既定の「新規の会話で始める」 */
export const SwitchOpened: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType({ canvasElement, account: TARGET });
    await expect(canvas.getByRole("radio", { name: "新規の会話で始める" })).toBeChecked();
  },
};

/** 「前の会話を引き継ぐ」を選んだ */
export const SwitchWithResume: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType({ canvasElement, account: TARGET });
    await userEvent.click(canvas.getByRole("radio", { name: "前の会話を引き継ぐ" }));
  },
};

/** 再起動を受け付けた。フォームを閉じ、起動中に戻るまで「再起動中」で押せなくする */
export const Restarting: Story = {
  beforeEach: () => {
    respond({ restart: () => { respond({ session: { ...RUNNING, status: "restarting" } }); return accepted(); } });
  },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType({ canvasElement, account: TARGET });
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await expect(await canvas.findByRole("button", { name: "再起動中" })).toBeDisabled();
  },
};

/** 再起動を受け付けて起動中に戻った。フォームを閉じ、使用中のアカウントを切り替え先の「指定したアカウント」にする */
export const Switched: Story = {
  beforeEach: () => {
    respond({ restart: () => { respond({ session: { ...RUNNING, account: TARGET, specified_account: TARGET } }); return accepted(); } });
  },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType({ canvasElement, account: TARGET });
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await expect(await canvas.findByText(TARGET)).toBeInTheDocument();
    await expect(canvas.getByText("指定したアカウント")).toBeInTheDocument();
    await expect(canvas.queryByRole("textbox", { name: "切り替え先のアカウント" })).toBeNull();
  },
};

/** 「新規の会話で再起動」を押した。前の会話を引き継がないことを確認ダイアログで問い、開いた直後はキャンセルにフォーカスを置く */
export const NewConversationConfirm: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    await clickWhenEnabled({ canvasElement, name: "新規の会話で再起動" });
    const dialog = await within(canvasElement.ownerDocument.body).findByRole("dialog", { name: "新規の会話で再起動しますか" });
    await expect(within(dialog).getByRole("button", { name: "キャンセル" })).toHaveFocus();
  },
};

/** 確認ダイアログで「新規の会話で再起動」を押した。アカウントを変えずに新規の会話の指定で依頼し、起動中に戻るまで押したボタンのアイコンを回して押せなくする */
export const NewConversationRestarting: Story = {
  beforeEach: () => {
    respond({ restart: () => { respond({ session: { ...RUNNING, status: "restarting" } }); return accepted(); } });
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await clickWhenEnabled({ canvasElement, name: "新規の会話で再起動" });
    const dialog = await within(canvasElement.ownerDocument.body).findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "新規の会話で再起動" }));
    await expect(await canvas.findByRole("button", { name: "新規の会話で再起動", busy: true })).toBeDisabled();
    await expect(canvas.getByRole("button", { name: "アカウント切り替え" })).toBeDisabled();
  },
};

/** 異常: 新規の会話での再起動を断られた（再起動の途中）。ボタンの下に理由を出す */
export const NewConversationRejected: Story = {
  beforeEach: () => {
    respond({
      restart: () =>
        HttpResponse.json(
          { type: "about:blank", title: "Conflict", status: 409, detail: "MindStella のセッションを再起動しています。起動中に戻ってから再起動してください", stage: "restarting" },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
    });
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await clickWhenEnabled({ canvasElement, name: "新規の会話で再起動" });
    const dialog = await within(canvasElement.ownerDocument.body).findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "新規の会話で再起動" }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("再起動しています");
  },
};

/** 異常: 切り替え先のアカウントが見つからない。入力欄の下に理由を出し、再起動しない */
export const AccountMissing: Story = {
  beforeEach: () => { respond({ restart: notFound("~/.claude-missing") }); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType({ canvasElement, account: "~/.claude-missing" });
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent("アカウントが見つかりません");
  },
};

/** 異常: 切り替え先のアカウントを借りられず、前のアカウントで起動し直した。使用中のアカウントの下に警告と理由を出す */
export const SwitchFailed: Story = {
  beforeEach: () => {
    respond({ session: { ...RUNNING, last_error: `account_switch: ${TARGET}を借りられなかったため、前の指定で起動した: 指定したアカウントは claude-balancer の設定にありません` } });
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByText("切り替え先のアカウントを借りられなかったため、前のアカウントで起動しました。")).toBeInTheDocument();
  },
};

/** 指摘の登録漏れの確認が無効（既定）。「コメント」のまとまりにチェックボックスを出す */
export const FeedbackCheckOff: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    await expect(await within(canvasElement).findByRole("checkbox", { name: "AI が作業を終える前に確認する" })).not.toBeChecked();
  },
};

/** 指摘の登録漏れの確認を有効にして、保存待ちに溜めた。設定の名前の右に保存待ちのマーカーを出す */
export const FeedbackCheckPending: Story = {
  beforeEach: () => {
    respond({ records: { ...RECORDS, settings: { ...RECORDS.settings, feedback_check: { enabled: true } } } });
    worker.use(http.get("*/api/edits", () => HttpResponse.json({ items: [{ id: "E-1", op: "setting", target: "settings", key: "feedback_check", value: { enabled: true }, created: "2026-12-26T00:00:00+00:00" }] })));
  },
  play: async ({ canvasElement }) => {
    await expect(await within(canvasElement).findByRole("checkbox", { name: "AI が作業を終える前に確認する" })).toBeChecked();
  },
};

/** 長い: 使用中のアカウントと切り替え先の入力に、切れ目の無い長いパスを入れる */
export const LongText: Story = {
  beforeEach: () => { respond({ session: { ...RUNNING, account: LONG_ACCOUNT, specified_account: LONG_ACCOUNT }, records: recordsWithLinks({ count: 3, title: "長い表示名の関連する場所", compactDocs: [LONG_PATH, "docs/M2.md"] }) }); },
  play: async ({ canvasElement }) => {
    await expectLinkCells(canvasElement);
    await openAndType({ canvasElement, account: LONG_ACCOUNT });
  },
};

/** 多い: 関連する場所を 20 件と、圧縮の後に注入する文書を 20 件持つ */
export const Many: Story = {
  beforeEach: () => { respond({ records: recordsWithLinks({ count: 20, title: "関連する場所", compactDocs: compactPaths({ count: 20 }) }) }); },
  play: async ({ canvasElement }) => { await expectLinkCells(canvasElement); },
};

/** 上限を超える: 使用中のアカウントと見つからない理由に、上限より長いパスを入れる */
export const OverLimit: Story = {
  beforeEach: () => { respond({ session: { ...RUNNING, account: OVER_ACCOUNT }, records: recordsWithLinks({ count: 25, title: "関連する場所", compactDocs: [OVER_PATH, ...compactPaths({ count: 24 })] }), restart: notFound(OVER_ACCOUNT) }); },
  play: async ({ canvasElement }) => {
    await expectLinkCells(canvasElement);
    const canvas = await openAndType({ canvasElement, account: OVER_ACCOUNT });
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await canvas.findByRole("alert");
  },
};

/** 空: MindStella のセッションを一度も作っていない。使用中のアカウントは「なし」で、切り替えと新規の会話での再起動は押せない */
export const Empty: Story = { beforeEach: () => { respond({ session: { status: "none", account: null, specified_account: null }, records: recordsWithLinks({ count: 0, title: "" }) }); } };

/** mdmark を待つ間（1 秒以上）。2 つの表のそれぞれの位置に、表の名前を入れた読み込み中の表示を出す。ほかの設定は使用できる */
export const TableLibraryLoading: Story = {
  beforeEach: () => {
    respond({ records: recordsWithLinks({ count: 2, title: "関連する場所", compactDocs: ["docs/M1.md", "docs/M2.md"] }) });
    return stallLibrary({ name: "mdmark", elapsed: 2000 });
  },
};

/** mdmark を 10 秒以上待っている。同じ位置の文言を、時間がかかっていることを伝える文言に替える */
export const TableLibrarySlow: Story = {
  beforeEach: () => {
    respond({ records: recordsWithLinks({ count: 2, title: "関連する場所", compactDocs: ["docs/M1.md", "docs/M2.md"] }) });
    return stallLibrary({ name: "mdmark", elapsed: 11_000 });
  },
};

/** 待ちの上限を超えたとき。2 つの表のそれぞれの位置に、表示できない理由を出す */
export const TableLibraryFailed: Story = {
  beforeEach: () => {
    respond({ records: recordsWithLinks({ count: 2, title: "関連する場所", compactDocs: ["docs/M1.md", "docs/M2.md"] }) });
    return failLibrary("mdmark");
  },
};
