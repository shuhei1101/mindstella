import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, test, vi } from "vitest";

import { stubRecords } from "@/testing/msw/fixtures";
import { DetailHeader, type DetailHeaderProps } from "@/features/detail/detail-panel/components/detail-header";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { sampleRecordLookup } from "@/testing/record-lookup";
import { server } from "@/testing/msw/server";
import { renderInPreviewRouter } from "@/testing/render";

vi.mock("@/shared/adapters/libraries", async (original) => ({ ...(await original<object>()), ...(await import("@/testing/libraries")) }));

const DATA = { decisions: [{ id: "D-2", title: "保存先を決める", status: "未決定" }], tasks: [], research: [], docs: [], terms: [], notes: [], logs: [], derived: { ready: [] }, settings: {}, bodies: {} } as unknown as MindmapData;

const props = (patch: Partial<DetailHeaderProps> = {}): DetailHeaderProps => ({
  item: DATA.decisions[0] as DetailHeaderProps["item"],
  kind: "decisions",
  index: buildIndex(DATA),
  full: false,
  editable: false,
  editing: false,
  pending: null,
  showTitle: false,
  lookup: sampleRecordLookup,
  onOpenRecord: vi.fn(),
  onToggleEdit: vi.fn(),
  onToggleFull: vi.fn(),
  onClose: vi.fn(),
  ...patch,
});

describe("DetailHeader", () => {
  // 見出しの切り替えのボタンを描き、押したタブを知らせる（正常系）
  test.each([
    { name: "with_comments", tabSwitch: { tab: "main" as const, comments: true, commentCount: 3 }, comment: "コメント（3 件）" },
    { name: "without_comments", tabSwitch: { tab: "main" as const, comments: false, commentCount: 0 }, comment: null },
  ])("detail_header_when_tab_switch ($name)", async ({ tabSwitch, comment }) => {
    // 準備
    const user = userEvent.setup();
    const onTab = vi.fn();
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ tabSwitch: { ...tabSwitch, onTab } })} /> });
    const main = await screen.findByRole("button", { name: "本文" });
    // 実行
    await user.click(screen.getByRole("button", { name: "関連" }));
    // 検証
    expect(main).toHaveAttribute("aria-pressed", "true");
    expect(onTab).toHaveBeenCalledWith("related");
    expect(screen.queryByRole("button", { name: /^コメント/ })?.getAttribute("aria-label") ?? null).toBe(comment);
  });

  // tabSwitch が null なら切り替えのボタンを描かない（正常系）
  test("detail_header_when_tab_switch (null)", async () => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ tabSwitch: null })} /> });
    await screen.findByRole("button", { name: "前の項目へ戻る" });
    // 検証
    expect(screen.queryByRole("button", { name: "本文" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "関連" })).not.toBeInTheDocument();
  });

  // 種類の文字・形式の札・目次・コメントの一覧のボタンを描かない（正常系）
  test("detail_header_when_removed_items", async () => {
    // 準備
    const doc = { id: "A-1", title: "目次の資料の題", status: "確認中", body: "docs/A-1.mark.md" };
    const data = { ...DATA, decisions: [], docs: [doc], bodies: { "docs/A-1.mark.md": "# 目的\n\n本文\n\n## 保存先" } } as unknown as MindmapData;
    // 実行
    await renderInPreviewRouter({ path: "/?tab=docs&id=A-1", ui: <DetailHeader {...props({ item: doc as DetailHeaderProps["item"], kind: "docs", index: buildIndex(data) })} /> });
    await screen.findByRole("button", { name: "前の項目へ戻る" });
    // 検証
    expect(screen.getByText("A-1")).toBeInTheDocument();
    expect(screen.queryByText("資料")).not.toBeInTheDocument();
    expect(screen.queryByText("MD")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "本文の目次" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /コメントの一覧を開く/ })).not.toBeInTheDocument();
  });

  // 項目のファイルのパスがあるときだけ、エクスポートの右にパスのコピーのボタンを描く（正常系）
  test.each([
    { name: "with_file_path", filePath: "/home/u/ws/docs/A-1.mark.md", expected: true },
    { name: "without_file_path", filePath: undefined, expected: false },
  ])("detail_header_when_copy_path ($name)", async ({ filePath, expected }) => {
    // 準備
    const doc = { id: "A-1", title: "資料の題", status: "確認中", body: "docs/A-1.mark.md", ...(filePath === undefined ? {} : { file_path: filePath }) };
    const data = { ...DATA, decisions: [], docs: [doc], bodies: { "docs/A-1.mark.md": "本文" } } as unknown as MindmapData;
    // 実行
    await renderInPreviewRouter({ path: "/?tab=docs&id=A-1", ui: <DetailHeader {...props({ item: doc as DetailHeaderProps["item"], kind: "docs", index: buildIndex(data) })} /> });
    const exportButton = await screen.findByRole("button", { name: "エクスポート" });
    // 検証
    const copy = screen.queryByRole("button", { name: "パスをコピー" });
    expect(copy !== null).toBe(expected);
    expect(copy === null || exportButton.compareDocumentPosition(copy) === Node.DOCUMENT_POSITION_FOLLOWING).toBe(true);
  });

  // 編集はアイコンだけのトグル（正常系）
  test.each([
    { name: "reading", editing: false, pressed: "false" },
    { name: "editing", editing: true, pressed: "true" },
  ])("detail_header_when_edit_toggle ($name)", async ({ editing, pressed }) => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ editable: true, editing })} /> });
    const edit = await screen.findByRole("button", { name: "編集する" });
    // 検証
    expect(edit).toHaveAttribute("aria-pressed", pressed);
    expect(edit.textContent).toBe("");
  });

  // 一覧の並びの前後を戻る・進むの左に描く（正常系）
  test.each([
    { sibling: { position: 2, total: 3, onPrev: vi.fn(), onNext: vi.fn() }, expected: true },
    { sibling: null, expected: false },
  ])("detail_header_when_sibling (expected: $expected)", async ({ sibling, expected }) => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ sibling })} /> });
    // 検証
    const back = await screen.findByRole("button", { name: "前の項目へ戻る" });
    const position = screen.queryByText("2 / 3");
    if (expected) {
      expect(position).toBeInTheDocument();
      expect(position?.compareDocumentPosition(back)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    } else {
      expect(position).toBeNull();
    }
  });

  // 履歴の端の向きのボタンは押せない理由を出す（正常系）
  test.each([
    { name: "head", trail: { items: ["D-2", "D-3"], position: 0, seqs: [0, 1] }, press: "前の項目へ戻る", back: "前の項目はありません", forward: null },
    { name: "tail", trail: { items: ["D-1", "D-2"], position: 1, seqs: [0, 1] }, press: "次の項目へ進む", back: null, forward: "次の項目はありません" },
    { name: "middle", trail: { items: ["D-1", "D-2", "D-3"], position: 1, seqs: [0, 1, 2] }, press: null, back: null, forward: null },
  ])("detail_header_when_history_edge ($name)", async ({ trail, press, back, forward }) => {
    // 準備
    const user = userEvent.setup();
    const { router } = await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props()} /> });
    await act(async () => {
      await router.navigate({ to: "/", search: { tab: "decisions", id: "D-2", f: {} }, replace: true, state: (previous) => ({ ...previous, trail, seq: trail.seqs[trail.position] }) });
    });
    const backButton = await screen.findByRole("button", { name: "前の項目へ戻る" });
    const forwardButton = screen.getByRole("button", { name: "次の項目へ進む" });
    // 実行
    if (press !== null) await user.click(screen.getByRole("button", { name: press }));
    // 検証
    for (const [button, reason] of [[backButton, back], [forwardButton, forward]] as const) {
      if (reason === null) {
        expect(button).not.toHaveAttribute("aria-disabled");
        expect(button).not.toHaveAttribute("aria-describedby");
      } else {
        expect(button).toHaveAttribute("aria-disabled", "true");
        expect(button).not.toBeDisabled();
        expect(button).toHaveAttribute("data-tooltip", reason);
        expect(button).toHaveAccessibleDescription(reason);
      }
    }
    expect(router.state.location.search).toMatchObject({ id: "D-2" });
  });

  // j・k で前後へ移る（正常系）
  test.each([
    { name: "j", init: { key: "j", code: "KeyJ" }, expected: "next" },
    { name: "k", init: { key: "k", code: "KeyK" }, expected: "prev" },
    { name: "入力欄の j", init: { key: "j", code: "KeyJ" }, inInput: true, expected: null },
    { name: "Ctrl+j", init: { key: "j", code: "KeyJ", ctrlKey: true }, expected: null },
    { name: "isComposing の j", init: { key: "j", code: "KeyJ", isComposing: true }, expected: null },
  ])("detail_header_when_key: $name", async ({ init, inInput = false, expected }) => {
    // 準備
    const onPrev = vi.fn();
    const onNext = vi.fn();
    await renderInPreviewRouter(
      { path: "/?tab=decisions&id=D-2", ui: <>
        <DetailHeader {...props({ sibling: { position: 2, total: 3, onPrev, onNext } })} />
        <input aria-label="入力欄" />
      </> },
    );
    await screen.findByText("2 / 3");
    const input = screen.getByRole("textbox", { name: "入力欄" });
    if (inInput) input.focus();
    // 実行
    fireEvent.keyDown(inInput ? input : document.body, { bubbles: true, cancelable: true, ...init });
    // 検証
    expect(onNext).toHaveBeenCalledTimes(expected === "next" ? 1 : 0);
    expect(onPrev).toHaveBeenCalledTimes(expected === "prev" ? 1 : 0);
  });

  // 見出しの星で登録する（正常系）
  test("detail_header_when_favorite", async () => {
    // 準備
    stubRecords({ favorites: [] });
    const posts: unknown[] = [];
    server.use(http.post("*/api/favorites", async ({ request }) => {
      posts.push(await request.json());
      return HttpResponse.json({ favorites: ["D-2"] });
    }));
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ editable: true })} /> });
    const star = await screen.findByRole("button", { name: "保存先を決めるをお気に入りに登録" });
    const edit = screen.getByRole("button", { name: "編集する" });
    // 実行
    await userEvent.click(star);
    // 検証
    expect(star.compareDocumentPosition(edit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await waitFor(() => { expect(star).toHaveAttribute("aria-pressed", "true"); });
    await waitFor(() => { expect(posts).toEqual([{ id: "D-2", favorite: true }]); });
  });

  // 一覧で場所を表示するボタンを、切り替えのボタンの後・星の前に描き、押せないときは理由を出す（正常系）
  test.each([
    { name: "enabled", disabled: null, title: "一覧で場所を表示する", called: 1 },
    { name: "hidden", disabled: "hidden" as const, title: "表示しない種類のため、一覧で場所を表示できません。", called: 0 },
    { name: "filtered", disabled: "filtered" as const, title: "絞り込みで一覧から除外されているため、一覧で場所を表示できません。", called: 0 },
  ])("detail_header_when_locate ($name)", async ({ disabled, title, called }) => {
    // 準備
    const user = userEvent.setup();
    const onLocate = vi.fn();
    const tabSwitch = { tab: "main" as const, onTab: vi.fn(), comments: true, commentCount: 0 };
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ tabSwitch, locate: { disabled, onLocate } })} /> });
    const button = await screen.findByRole("button", { name: "一覧で場所を表示する" });
    // 実行
    await user.click(button);
    // 検証
    expect(button).toHaveAttribute("data-tooltip", title);
    expect(button).toHaveAccessibleDescription(disabled === null ? "" : title);
    expect(button.getAttribute("aria-disabled")).toBe(disabled === null ? null : "true");
    expect(onLocate).toHaveBeenCalledTimes(called);
    const tab = screen.getByRole("button", { name: /^コメント/ });
    const star = screen.getByRole("button", { name: /お気に入りに登録/ });
    expect(tab.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(button.compareDocumentPosition(star) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  // locate が null ならボタンを描かない（正常系）
  test("detail_header_when_locate (null)", async () => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ locate: null })} /> });
    await screen.findByRole("button", { name: "前の項目へ戻る" });
    // 検証
    expect(screen.queryByRole("button", { name: "一覧で場所を表示する" })).not.toBeInTheDocument();
  });

  // 全画面かどうかで、横にスクロールする並びの中と右端のボタンを切り替える（正常系）
  test.each([
    { name: "panel", full: false, inRow: "全画面表示", atEnd: "詳細を閉じる", toggle: "全画面表示", absent: ["元の大きさに戻す"] },
    { name: "full", full: true, inRow: null, atEnd: "元の大きさに戻す", toggle: "元の大きさに戻す", absent: ["全画面表示", "詳細を閉じる"] },
  ])("detail_header_when_full ($name)", async ({ full, inRow, atEnd, toggle, absent }) => {
    // 準備
    const user = userEvent.setup();
    const onToggleFull = vi.fn();
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ full, onToggleFull })} /> });
    const row = (await screen.findByRole("button", { name: "次の項目へ進む" })).parentElement;
    // 実行
    await user.click(screen.getByRole("button", { name: toggle }));
    // 検証
    expect(onToggleFull).toHaveBeenCalledTimes(1);
    if (inRow !== null) expect(row).toContainElement(screen.getByRole("button", { name: inRow }));
    expect(row).not.toContainElement(screen.getByRole("button", { name: atEnd }));
    for (const name of absent) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });

  // 編集できない指定では「編集する」のボタンを描かない（正常系）
  test("detail_header_when_not_editable", async () => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ editable: false })} /> });
    await screen.findByRole("button", { name: "前の項目へ戻る" });
    // 検証
    expect(screen.queryByRole("button", { name: "編集する" })).not.toBeInTheDocument();
  });

  // 変換で表示する外部の資料も Markdown としてエクスポートを描く（正常系）
  test("detail_header_when_converted_external", async () => {
    // 準備
    const doc = { id: "A-1", title: "プロンプト 1", status: "下書き", external: { source: "ext", ref: "develop", path: "content/prompts/p1.yaml" } };
    const data = {
      ...DATA,
      decisions: [],
      docs: [doc],
      external_docs: { "A-1": { status: "ok", missing: null, body: "# プロンプト 1\n", marked_body: null, body_format: "converted", conversion_error: null } },
    } as unknown as MindmapData;
    // 実行
    await renderInPreviewRouter({ path: "/?tab=docs&id=A-1", ui: <DetailHeader {...props({ item: doc as DetailHeaderProps["item"], kind: "docs", index: buildIndex(data) })} /> });
    await screen.findByRole("button", { name: "前の項目へ戻る" });
    // 検証
    expect(screen.getByRole("button", { name: "エクスポート" })).toBeInTheDocument();
  });
});

describe("DetailHeader tooltips", () => {
  // 右端のボタンのツールチップ（正常系）
  test.each([
    { full: false, name: "詳細を閉じる", title: "閉じる（Esc）" },
    { full: true, name: "元の大きさに戻す", title: "元の大きさに戻す（Esc）" },
  ])("detail_header_when_close_title ($name)", async ({ full, name, title }) => {
    // 実行
    await renderInPreviewRouter({ path: "/?tab=decisions&id=D-2", ui: <DetailHeader {...props({ full })} /> });
    // 検証
    expect(await screen.findByRole("button", { name })).toHaveAttribute("data-tooltip", title);
    expect(screen.getByRole("button", { name })).toHaveAttribute("aria-keyshortcuts", "Escape");
  });
});
