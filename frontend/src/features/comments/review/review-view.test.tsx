import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";

import { resetVoiceStore } from "@/shared/stores/voice-store";
import { installFakeMedia, removeFakeMedia } from "@/testing/fake-media";
import { installFakeWakeLock, removeFakeWakeLock } from "@/testing/fake-wake-lock";
import { CLAUDE_MD_FILES } from "@/testing/msw/claude-md";
import { stubRecords } from "@/testing/msw/fixtures";
import { server } from "@/testing/msw/server";
import { renderRoute } from "@/testing/render";

/** 上のフォルダの CLAUDE.md の向け先 */
const VIDEO_TARGET = CLAUDE_MD_FILES.find((file) => file.id === "video")?.target ?? "";

const items = [
  { id: "C-1", target: "D-1", target_title: "D-1の題", loc: null, thread: null, body: "一つ目", created: "2026-11-01T00:00:00+00:00" },
  { id: "C-2", target: "D-1", target_title: "D-1の題", loc: null, thread: null, body: "二つ目", created: "2026-11-01T00:01:00+00:00" },
];

afterEach(() => {
  resetVoiceStore();
  removeFakeMedia();
  removeFakeWakeLock();
});

describe("ReviewView", () => {
  // まとめて送信（正常系）
  test("review_view", async () => {
    // 準備
    const bodies: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.post("/api/comments/send", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ sent: "2026-11-01T00:02:00+00:00", items: [], entered: true }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments&review=1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /まとめて送信（2 件）/ }));
    // 検証
    await waitFor(() => { expect(bodies).toEqual([{ ids: ["C-1", "C-2"] }]); });
  });

  // 箇所が合わない（異常系）
  test("review_view_when_stale", async () => {
    // 準備
    stubRecords({ docs: [{ id: "A-1", title: "A-1の題", status: "下書き", body: "docs/A-1.md" }], bodies: { "docs/A-1.md": "一行" } });
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [{ ...items[0], target: "A-1", loc: { kind: "body", start: 3, end: 3, key: null, text: "三行目" } }], drafts: [] })),
      http.post("/api/comments/send", () =>
        HttpResponse.json(
          { type: "about:blank", title: "Conflict", status: 409, detail: "箇所が合いません", stale: [{ id: "C-1", reason: "本文の 3 行目がありません" }] },
          { status: 409, headers: { "Content-Type": "application/problem+json" } },
        ),
      ),
    );
    renderRoute("/?panel=comments&review=1");
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: /まとめて送信/ }));
    // 検証
    expect(await screen.findByRole("alert")).toHaveTextContent("本文の 3 行目がありません");
    expect(screen.getByRole("button", { name: "箇所を解除" })).toBeInTheDocument();
  });

  // 箇所が合わない失敗の後に、ほかの書き込みとの競合で中止された場合は、今回の理由のみを表示する（異常系）
  test("review_view_when_concurrent_write_after_stale", async () => {
    // 準備
    const base = { type: "about:blank", title: "Conflict", status: 409 };
    const replies = [
      { ...base, detail: "箇所が合いません", stale: [{ id: "C-1", reason: "本文の 3 行目がありません" }] },
      { ...base, detail: "記録がほかから書き換えられました: decisions.yaml" },
    ];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.post("/api/comments/send", () => HttpResponse.json(replies.shift(), { status: 409, headers: { "Content-Type": "application/problem+json" } })),
    );
    renderRoute("/?panel=comments&review=1");
    await userEvent.click(await screen.findByRole("button", { name: /まとめて送信/ }));
    await screen.findByText("本文の 3 行目がありません");
    // 実行
    await userEvent.click(screen.getByRole("button", { name: /まとめて送信/ }));
    // 検証
    expect(await screen.findByText("送信できませんでした。記録がほかから書き換えられました: decisions.yaml")).toBeInTheDocument();
    expect(screen.queryByText("本文の 3 行目がありません")).not.toBeInTheDocument();
  });
});

describe("ReviewView の案の選択", () => {
  // 案の選択の行は案の記号と中身だけを出し、修正のボタンを出さない（正常系）
  test("review_view_when_choice", async () => {
    // 準備
    stubRecords({ decisions: [{ id: "D-1", title: "D-1の題", status: "未決定", options: [{ key: "A", content: "案 A の中身" }, { key: "B", content: "案 B の中身" }] }] });
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items: [{ id: "C-1", target: "D-1", target_title: "D-1の題", loc: null, thread: null, choice: { key: "B" }, created: "2026-11-01T00:00:00+00:00" }], drafts: [] })),
    );
    // 実行
    renderRoute("/?panel=comments&review=1");
    const check = await screen.findByRole("checkbox", { name: "D-1 への案の選択を送信する" });
    const row = check.closest("li");
    if (row === null) throw new Error("案の選択の行がありません");
    // 検証（札・タイトル・案の記号と中身があり、一言と修正のボタンが無い）
    expect(within(row).getByText("案の選択")).toBeInTheDocument();
    expect(row).toHaveTextContent("D-1の題");
    expect(row).toHaveTextContent("案 B");
    expect(row).toHaveTextContent("案 B の中身");
    expect(row).not.toHaveTextContent("一言なし");
    expect(within(row).queryByRole("button", { name: /修正/ })).not.toBeInTheDocument();
  });
});

describe("ReviewView の修正の音声入力", () => {
  // 修正の入力のマイクで録音して文字起こしの結果が入力欄に入る（正常系）
  test("review_view_when_edit_voice", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const added: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        return HttpResponse.json({ id: "C-9", created: "t", count: 3 }, { status: 201 });
      }),
    );
    renderRoute("/?panel=comments&review=1");
    const [start] = await screen.findAllByRole("button", { name: "D-1 へのコメントを修正" });
    if (start === undefined) throw new Error("修正のボタンが無い");
    await userEvent.click(start);
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "音声で入力" }));
    await userEvent.click(await screen.findByRole("button", { name: "挿入" }));
    // 検証
    await waitFor(() => { expect(screen.getByRole<HTMLTextAreaElement>("textbox", { name: /の本文$/ }).value).toContain("案 A にする"); });
    expect(screen.getByText("文字起こしの結果を挿入しました。")).toBeInTheDocument();
    expect(added).toEqual([]);
  });

  // 「修正」で終えたら挿入した全文で書き込みを修正し、行を閉じてその行の修正のボタンへフォーカスを移す（正常系）
  test("review_view_when_edit_voice_edited", async () => {
    // 準備
    installFakeMedia();
    installFakeWakeLock();
    const edited: unknown[] = [];
    const added: unknown[] = [];
    server.use(
      http.get("/api/comments", () => HttpResponse.json({ items, drafts: [] })),
      http.get("/api/transcription", () => HttpResponse.json({ available: true, reason: null, detail: null, presets: [], preset: null })),
      http.post("/api/transcriptions", () => HttpResponse.json({ text: "案 A にする" })),
      http.post("/api/comments", async ({ request }) => {
        added.push(await request.json());
        return HttpResponse.json({ id: "C-9", created: "t", count: 3 }, { status: 201 });
      }),
      http.patch("/api/comments/:id", async ({ params, request }) => {
        const body = (await request.json()) as { body: string };
        edited.push({ id: params["id"], ...body });
        return HttpResponse.json({ id: params["id"], body: body.body, loc: null });
      }),
    );
    renderRoute("/?panel=comments&review=1");
    const [start] = await screen.findAllByRole("button", { name: "D-1 へのコメントを修正" });
    if (start === undefined) throw new Error("修正のボタンが無い");
    await userEvent.click(start);
    // 実行
    await userEvent.click(await screen.findByRole("button", { name: "音声で入力" }));
    await userEvent.click(await screen.findByRole("button", { name: "修正" }));
    // 検証
    await waitFor(() => { expect(edited).toHaveLength(1); });
    expect((edited as { body: string }[])[0]?.body).toContain("案 A にする");
    expect(added).toEqual([]);
    await waitFor(() => { expect(screen.queryByRole("textbox", { name: /の本文$/ })).toBeNull(); });
    const [after] = screen.getAllByRole("button", { name: "D-1 へのコメントを修正" });
    await waitFor(() => expect(after).toHaveFocus());
  });

  // CLAUDE.md へのコメントの向けた先はファイル名にし、一覧にあれば押せる（正常系）
  test.each([
    { name: "local", target: "local-rule", file: "CLAUDE.local.md", rule: "local" },
    { name: "ancestor", target: VIDEO_TARGET, file: "CLAUDE.md", rule: "video" },
    { name: "not_applied", target: "claude-md:/x/rules.md", file: "rules.md", rule: null },
  ])("review_view_when_claude_md ($name)", async ({ target, file, rule }) => {
    // 準備
    const local = [{ id: "C-1", target, target_title: file, loc: null, thread: null, body: "表の列を見直したい", created: "2026-11-01T00:00:00+00:00" }];
    server.use(http.get("/api/comments", () => HttpResponse.json({ items: local, drafts: [] })));
    renderRoute("/?panel=comments&review=1");
    // 実行
    expect(await screen.findByRole("checkbox", { name: `${file} へのコメントを送信する` })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `${file} へのコメントを修正` })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `${file} へのコメントを削除` })).toBeInTheDocument();
    const name = new RegExp(`^${file}(?! へのコメント)`);
    if (rule === null) {
      // 検証（一覧に無い）
      await waitFor(() => { expect(screen.queryByRole("button", { name })).toBeNull(); });
      return;
    }
    await waitFor(() => { expect(screen.getByRole("button", { name })).toBeEnabled(); });
    await userEvent.click(screen.getByRole("button", { name }));
    // 検証
    await waitFor(() => { expect(new URLSearchParams(window.location.search).get("rule")).toBe(rule); });
  });
});
