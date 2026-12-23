import { cleanup, render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";

import { App } from "@/app/app";
import { createQueryClient } from "@/app/query-client";
import { createAppRouter } from "@/app/router";
import { RELOAD_LOG_KEY, type ReloadLogEntry } from "@/shared/adapters/reload-log";
import { resetEmbeddedDataForTest } from "@/shared/core/embedded";
import * as escapeOverlays from "@/shared/core/escape-overlays";
import { FakeEventSource } from "@/testing/fake-event-source";
import { RECORDS } from "@/testing/msw/handlers";
import { server } from "@/testing/msw/server";

describe("App", () => {
  afterEach(() => {
    // ツールチップの要素を body の直下に描くため、body を空にする前に描画を外す
    cleanup();
    document.body.replaceChildren();
    resetEmbeddedDataForTest();
    FakeEventSource.last = undefined;
  });

  // ルートの画面を描く（正常系）
  test("app", async () => {
    // 準備
    vi.stubGlobal("EventSource", FakeEventSource);
    window.history.replaceState(null, "", "/");
    const queryClient = createQueryClient();
    const router = createAppRouter(queryClient);
    // 実行
    render(<App queryClient={queryClient} router={router} />);
    // 検証
    expect(await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" })).toBeInTheDocument();
    expect(FakeEventSource.last?.url).toBe("/api/events");
  });

  // ツールチップの要素を画面全体で 1 つ配置する（正常系）
  test("app_tooltip_layer", async () => {
    // 準備
    vi.stubGlobal("EventSource", FakeEventSource);
    window.history.replaceState(null, "", "/");
    const queryClient = createQueryClient();
    // 実行
    render(<App queryClient={queryClient} router={createAppRouter(queryClient)} />);
    await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" });
    // 検証
    expect(document.querySelectorAll("[data-tooltip-layer]")).toHaveLength(1);
  });

  // 配る書き出しは書き換えの通知へつながない（正常系）
  test("app_when_embedded", async () => {
    // 準備
    vi.stubGlobal("EventSource", FakeEventSource);
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = JSON.stringify(RECORDS);
    document.body.append(data);
    window.history.replaceState(null, "", "/x/export.html#/");
    const queryClient = createQueryClient();
    const router = createAppRouter(queryClient);
    // 実行
    render(<App queryClient={queryClient} router={router} />);
    // 検証
    expect(await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" })).toBeInTheDocument();
    expect(FakeEventSource.last).toBeUndefined();
  });

  // 開いたことを読み込み直しの記録に残す（正常系）
  test("app_reload_log", async () => {
    // 準備
    vi.stubGlobal("EventSource", FakeEventSource);
    server.use(http.post("/api/reload-log", () => HttpResponse.json({}, { status: 500 })));
    window.history.replaceState(null, "", "/");
    const queryClient = createQueryClient();
    // 実行
    const { unmount } = render(<App queryClient={queryClient} router={createAppRouter(queryClient)} />);
    await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" });
    const served = JSON.parse(localStorage.getItem(RELOAD_LOG_KEY) ?? "[]") as ReloadLogEntry[];
    unmount();
    localStorage.clear();
    resetEmbeddedDataForTest();
    // 準備: 配る書き出し
    const data = document.createElement("script");
    data.type = "application/json";
    data.id = "mindmap-data";
    data.textContent = JSON.stringify(RECORDS);
    document.body.append(data);
    window.history.replaceState(null, "", "/x/export.html#/");
    const embeddedClient = createQueryClient();
    // 実行
    render(<App queryClient={embeddedClient} router={createAppRouter(embeddedClient)} />);
    await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" });
    // 検証
    expect(served.filter((entry) => entry.event === "page_open")).toHaveLength(1);
    expect(localStorage.getItem(RELOAD_LOG_KEY)).toBeNull();
  });
});

describe("App Esc", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  // どのモーダルの処理より先に、Esc を押した時点を記録する（正常系）
  test("app_escape_state", async () => {
    // 準備
    vi.stubGlobal("EventSource", FakeEventSource);
    window.history.replaceState(null, "", "/");
    const order: string[] = [];
    const add = window.addEventListener.bind(window);
    vi.spyOn(window, "addEventListener").mockImplementation((type: string, listener: EventListenerOrEventListenerObject, options?: boolean | AddEventListenerOptions) => {
      if (type === "keydown") order.push("keydown");
      add(type, listener, options);
    });
    vi.spyOn(escapeOverlays, "watchEscapeState").mockImplementation(() => {
      order.push("watch");
      return () => undefined;
    });
    const queryClient = createQueryClient();
    // 実行
    render(<App queryClient={queryClient} router={createAppRouter(queryClient)} />);
    await screen.findByRole("heading", { level: 1, name: "要件出しのスキル mindmap を設計する" });
    // 検証
    expect(order[0]).toBe("watch");
    expect(order).toContain("keydown");
  });
});
