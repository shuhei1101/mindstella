// Provider とルーターつきで画面を描く（使用した QueryClient も返却する）
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";

import { createQueryClient } from "@/app/query-client";
import { createAppRouter } from "@/app/router";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";
import { parsePreviewSearch, parseSearchString, stringifySearchString } from "@/shared/core/preview-search";
import { FakeEventSource } from "@/testing/fake-event-source";

/** URL のパスでルートを開き、その画面を描く */
export const renderRoute = (path: string) => {
  vi.stubGlobal("EventSource", FakeEventSource);
  window.history.replaceState(null, "", path);
  const queryClient = createQueryClient();
  const router = createAppRouter(queryClient);
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  );
  return { ...rendered, queryClient };
};

/** メモリの履歴のルーターの中で hook を呼び、最新の戻り値と履歴を返却する */
export const renderPreviewHook = async <T,>({ path, useHook }: { path: string; useHook: () => T }) => {
  const result: { current: T | undefined } = { current: undefined };
  const Host = () => {
    result.current = useHook();
    return null;
  };
  const rootRoute = createRootRoute();
  const indexRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", validateSearch: parsePreviewSearch, component: Host });
  const history = createMemoryHistory({ initialEntries: [path] });
  const router = createRouter({ routeTree: rootRoute.addChildren([indexRoute]), history, parseSearch: parseSearchString, stringifySearch: stringifySearchString });
  const queryClient = createQueryClient();
  const { unmount } = render(
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  );
  await waitFor(() => {
    if (result.current === undefined) throw new Error("hook がまだ呼ばれていない");
  });
  return { result: result as { current: T }, history, router, queryClient, unmount };
};

/** メモリの履歴のルーターの中で部品を描く（ルーターの hook を使用する部品を単体で描くとき） */
export const renderInPreviewRouter = async ({ path, ui }: { path: string; ui: ReactNode }) => {
  const rootRoute = createRootRoute();
  const indexRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", validateSearch: parsePreviewSearch, component: () => ui });
  const history = createMemoryHistory({ initialEntries: [path] });
  const router = createRouter({ routeTree: rootRoute.addChildren([indexRoute]), history, parseSearch: parseSearchString, stringifySearch: stringifySearchString });
  const queryClient = createQueryClient();
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>,
  );
  await waitFor(() => {
    if (router.state.status !== "idle") throw new Error("ルーターがまだ準備中");
  });
  return { ...rendered, history, router };
};
