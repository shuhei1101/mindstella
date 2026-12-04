// 設定の画面のストーリー。MindStella のセッションの状態と再起動の応答は MSW が返却する
import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";

import { WorkspaceSettingsScreen } from "@/features/settings/workspace-settings/workspace-settings-screen";
import { worker } from "@/testing/msw/browser";
import { LOCAL_RULE, RECORDS } from "@/testing/msw/handlers";
import { InStoryRouter } from "@/testing/story-router";
import { LOCAL_RULE_TARGET, type BlockedEdit } from "@/shared/core/edits";
import { useEditSessionStore } from "@/shared/stores/edit-session-store";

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

/** 関連する場所を n 件持つ記録 */
const recordsWithLinks = (count: number, title: string) => ({
  ...RECORDS,
  settings: { ...RECORDS.settings, links: Array.from({ length: count }, (_, at) => ({ title: `${title}${String(at + 1)}`, url: `https://example.test/${String(at + 1)}` })) },
});

/** ローカルルールの応答 */
type LocalRuleReply = { content: string | null };

const LOCAL_RULE_REPLY: LocalRuleReply = { content: LOCAL_RULE };

/** 決まりを n 行持つローカルルールの本文 */
const localRuleWithRows = (count: number, rule: string) =>
  ["# ローカルルール", "", "| 対象 | 決まり | 出典 |", "| --- | --- | --- |", ...Array.from({ length: count }, (_, at) => `| 対象${String(at + 1)} | ${rule}${String(at + 1)} | S-${String(at + 1)} |`), ""].join("\n");

/** 溜めた本文（決まり R2 を削除して R3 を追加した） */
const STAGED_RULE = LOCAL_RULE.replace("| 資料 | 出典の無い数字は資料に入れない | D-1 |\n", "| 検討事項 | 案は 3 つまでに絞る | S-2 |\n");

/** 長い・上限を超える場面の、切れ目の無い決まりの文 */
const LONG_RULE = `資料に載せる図は左から右へ描き、ノードの名前は記録の用語集のタイトルにそろえ、${"凡例と注釈を図の下に置いて読み手が図だけで意味をたどれるようにする".repeat(3)}`;
const OVER_PATH = `docs/${"very-long-folder-name-without-any-breaks-".repeat(8)}rule.md`;

/** ローカルルールの保存待ちの編集 */
const LOCAL_RULE_EDIT = { id: "E-1", target: LOCAL_RULE_TARGET, op: "set", key: "body", value: STAGED_RULE, before: LOCAL_RULE, created: "2026-12-04T05:00:00+00:00" };

type RespondOptions = { session?: SessionReply; restart?: () => Response; records?: object; localRule?: LocalRuleReply; edits?: object[]; blocked?: BlockedEdit[] };

const respond = ({ session = RUNNING, restart = accepted, records = RECORDS, localRule = LOCAL_RULE_REPLY, edits = [], blocked = [] }: RespondOptions = {}) => {
  useEditSessionStore.getState().setBlocked(blocked);
  worker.use(
    http.get("*/api/local-rule", () => HttpResponse.json(localRule)),
    http.get("*/api/edits", () => HttpResponse.json({ items: edits, count: edits.length })),
    http.get("*/api/records", () => HttpResponse.json(records)),
    http.get("*/api/session", () => HttpResponse.json({ last_error: null, waiting: 0, warnings: [], ...session })),
    http.post("*/api/session/restart", restart),
  );
};

/** 「アカウント切り替え」を開き、切り替え先のアカウントを入力する */
const openAndType = async (canvasElement: HTMLElement, account: string) => {
  const canvas = within(canvasElement);
  await userEvent.click(await canvas.findByRole("button", { name: "アカウント切り替え" }));
  await userEvent.type(await canvas.findByLabelText("切り替え先のアカウント"), account);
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

/** claude-balancer が選んだアカウントで起動中。使用中のアカウントと「アカウント切り替え」を出す */
export const Default: Story = { beforeEach: () => { respond(); } };

/** 指定したアカウントで起動中 */
export const SpecifiedAccount: Story = { beforeEach: () => { respond({ session: { ...RUNNING, specified_account: "~/.claude-mindstella" } }); } };

/** 「アカウント切り替え」を開き、切り替え先を入力した。会話は既定の「新規の会話で始める」 */
export const SwitchOpened: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType(canvasElement, TARGET);
    await expect(canvas.getByRole("radio", { name: "新規の会話で始める" })).toBeChecked();
  },
};

/** 「前の会話を引き継ぐ」を選んだ */
export const SwitchWithResume: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType(canvasElement, TARGET);
    await userEvent.click(canvas.getByRole("radio", { name: "前の会話を引き継ぐ" }));
  },
};

/** 再起動を受け付けた。フォームを閉じ、起動中に戻るまで「再起動中」で押せなくする */
export const Restarting: Story = {
  beforeEach: () => {
    respond({ restart: () => { respond({ session: { ...RUNNING, status: "restarting" } }); return accepted(); } });
  },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType(canvasElement, TARGET);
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
    const canvas = await openAndType(canvasElement, TARGET);
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await expect(await canvas.findByText(TARGET)).toBeInTheDocument();
    await expect(canvas.getByText("指定したアカウント")).toBeInTheDocument();
    await expect(canvas.queryByLabelText("切り替え先のアカウント")).toBeNull();
  },
};

/** 異常: 切り替え先のアカウントが見つからない。入力欄の下に理由を出し、再起動しない */
export const AccountMissing: Story = {
  beforeEach: () => { respond({ restart: notFound("~/.claude-missing") }); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType(canvasElement, "~/.claude-missing");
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

/** 長い: 使用中のアカウントと切り替え先の入力に、切れ目の無い長いパスを入れる */
export const LongText: Story = {
  beforeEach: () => { respond({ session: { ...RUNNING, account: LONG_ACCOUNT, specified_account: LONG_ACCOUNT }, records: recordsWithLinks(3, "長い表示名の関連する場所"), localRule: { ...LOCAL_RULE_REPLY, content: localRuleWithRows(3, LONG_RULE) } }); },
  play: async ({ canvasElement }) => { await openAndType(canvasElement, LONG_ACCOUNT); },
};

/** 多い: 関連する場所を 20 件持つ */
export const Many: Story = { beforeEach: () => { respond({ records: recordsWithLinks(20, "関連する場所"), localRule: { ...LOCAL_RULE_REPLY, content: localRuleWithRows(40, "決まり") } }); } };

/** 上限を超える: 使用中のアカウントと見つからない理由に、上限より長いパスを入れる */
export const OverLimit: Story = {
  beforeEach: () => { respond({ session: { ...RUNNING, account: OVER_ACCOUNT }, records: recordsWithLinks(25, "関連する場所"), restart: notFound(OVER_ACCOUNT), localRule: { content: localRuleWithRows(120, `${OVER_PATH} の決まり`) } }); },
  play: async ({ canvasElement }) => {
    const canvas = await openAndType(canvasElement, OVER_ACCOUNT);
    await userEvent.click(canvas.getByRole("button", { name: "再起動" }));
    await canvas.findByRole("alert");
  },
};

/** 空: MindStella のセッションを一度も作っていない。使用中のアカウントは「なし」で、切り替えは押せない */
export const Empty: Story = { beforeEach: () => { respond({ session: { status: "none", account: null, specified_account: null }, records: recordsWithLinks(0, ""), localRule: { content: null } }); } };

/** ローカルルールの「編集」を開いた。CLAUDE.md の本文を Markdown のまま入力欄に出す */
export const LocalRuleEditing: Story = {
  beforeEach: () => { respond(); },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "編集" }));
    await expect(canvas.getByLabelText("ローカルルールの本文")).toHaveValue(LOCAL_RULE);
  },
};

/** ローカルルールの編集を保存待ちに溜めた。溜めた本文を描き、保存待ちのマーカーを出す */
export const LocalRuleStaged: Story = { beforeEach: () => { respond({ edits: [LOCAL_RULE_EDIT] }); } };

/** CLAUDE.md が無い。空の表示と「編集」を出す */
export const LocalRuleMissing: Story = { beforeEach: () => { respond({ localRule: { content: null } }); } };

/** 異常: 溜めた後に CLAUDE.md が書き換わった。書き込めない理由と、編集を取り消すボタンを出す */
export const LocalRuleBlocked: Story = {
  beforeEach: () => {
    respond({ localRule: { content: `${LOCAL_RULE}| 検討事項 | 案は 3 つまでに絞る | S-2 |\n` }, edits: [LOCAL_RULE_EDIT], blocked: [{ id: "E-1", reason: "changed", detail: "保存待ちに溜めた後に CLAUDE.md が書き換わったため、書き込めません。編集を取り消して、今の本文から編集してください。", refs: [] }] });
  },
};

/** 異常: CLAUDE.md を読み込めない。読み込めない旨を出す */
export const LocalRuleLoadFailed: Story = {
  beforeEach: () => {
    respond();
    worker.use(http.get("*/api/local-rule", () => HttpResponse.json({ type: "about:blank", title: "Internal Server Error", status: 500, detail: "CLAUDE.md を読み込めません" }, { status: 500, headers: { "Content-Type": "application/problem+json" } })));
  },
};
