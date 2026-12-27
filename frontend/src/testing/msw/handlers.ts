// 配信の API の MSW の handler（Storybook・Vitest で共有する）
import { http, HttpResponse } from "msw";

import { claudeMdHandlers } from "@/testing/msw/claude-md";

// 概要とトップバーが読み込む記録の最小の構造
export const RECORDS = {
  settings: { summary: "要件出しのスキル mindmap を設計する", links: [] },
  decisions: [
    { id: "D-1", title: "D-1の題", status: "未決定" },
    { id: "D-3", title: "D-3の題", status: "要見直し" },
  ],
  tasks: [{ id: "T-1", title: "T-1の題", status: "進行中" }],
  research: [],
  docs: [{ id: "A-1", title: "A-1の題", status: "確認中" }],
  terms: [],
  notes: [],
  logs: [],
  bodies: {},
  marked_bodies: {},
  changes: { last_seq: 0, turn_seq: 0, turn_at: null, sets: [], pending: { added: [], changed: [] } },
  derived: { ready: ["D-1"] },
  built_at: "2026-11-04T02:21:00+00:00",
  settings_problem: null,
  favorites: [],
};

/** ローカルルール（ワークスペースの直下の CLAUDE.local.md）の本文 */
export const LOCAL_RULE = `# ローカルルール

## 暫定ルール

| 区分 | ルール | 削除条件 |
| --- | --- | --- |
| 図 | 図は左から右へ描く | 図の向きの決まりを原本へ追加した |
`;

/** ワークスペースルール（直下の CLAUDE.md が指す原本）の本文 */
export const WORKSPACE_RULE = `# ワークスペースルール

| 区分 | ルール | 備考 |
| --- | --- | --- |
| 資料 | 出典の無い数字は資料に入れない |  |
`;

/** ルールの応答。ローカルルールは通常のファイル、ワークスペースルールは原本へのリンク */
export const ruleReply = (rule: "local" | "workspace"): { content: string | null; path: string; state: string; link_to: string | null } =>
  rule === "local"
    ? { content: LOCAL_RULE, path: "/home/u/ws/CLAUDE.local.md", state: "file", link_to: null }
    : { content: WORKSPACE_RULE, path: "/home/u/ws/CLAUDE.md", state: "linked", link_to: "/home/u/repo/mindstella/plugins/mindstella/content/workspace-rules.md" };

export const handlers = [
  http.get("*/api/records", () => HttpResponse.json(RECORDS)),
  http.get("*/api/comments", () => HttpResponse.json({ items: [{ id: "C-1" }, { id: "C-2" }], drafts: [] })),
  http.get("*/api/edits", () => HttpResponse.json({ items: [] })),
  http.get("*/api/threads", () => HttpResponse.json({ threads: [] })),
  http.post("*/api/favorites", async ({ request }) => {
    const body = (await request.json()) as { id: string; favorite: boolean };
    return HttpResponse.json({ favorites: body.favorite ? [body.id] : [] });
  }),
  http.post("*/api/edits", () => HttpResponse.json({ id: "E-1", target: "D-1", count: 1 }, { status: 201 })),
  http.delete("*/api/edits/:id", ({ params }) => HttpResponse.json({ removed: [params["id"]], count: 0 })),
  http.post("*/api/edits/save", () => HttpResponse.json({ set: "V-1", at: "2026-11-04T02:21:00+00:00", added: [], changed: [], removed: [], settings: [], local_rule: false })),
  http.post("*/api/comments", () => HttpResponse.json({ id: "C-3", created: "2026-11-04T02:21:00+00:00", count: 3 }, { status: 201 })),
  http.patch("*/api/comments/:id", async ({ params, request }) => HttpResponse.json({ id: params["id"], body: "", loc: null, ...((await request.json()) as object) })),
  http.delete("*/api/comments/:id", ({ params }) => HttpResponse.json({ id: params["id"], target: null, loc: null, thread: null, body: "", created: "2026-11-04T02:21:00+00:00", count: 1 })),
  http.post("*/api/comments/send", () => HttpResponse.json({ sent: "2026-11-04T02:21:00+00:00", items: [], entered: true }, { status: 201 })),
  http.put("*/api/drafts", () => new HttpResponse(null, { status: 204 })),
  http.patch("*/api/threads/:id", async ({ params, request }) => {
    const { status } = (await request.json()) as { status: string };
    return HttpResponse.json({ id: params["id"], status: status === "keep" ? "open" : status, kept: status === "keep", changed: true });
  }),
  http.post("*/api/threads/:id/seen", ({ params }) => HttpResponse.json({ id: params["id"], seen: [] })),
  http.get("*/api/session", () => HttpResponse.json({ status: "running", last_error: null, waiting: 0, warnings: [] })),
  http.post("*/api/session/restart", () => HttpResponse.json({ status: "restarting", warnings: [] }, { status: 202 })),
  http.get("*/api/external-docs/:id/commit-check", () => HttpResponse.json({ uncommittable: null })),
  ...claudeMdHandlers(),
  http.get("*/api/rules/local", () => HttpResponse.json(ruleReply("local"))),
  http.get("*/api/rules/workspace", () => HttpResponse.json(ruleReply("workspace"))),
  http.put("*/api/config/display", async ({ request }) => HttpResponse.json({ display: await request.json() })),
];
