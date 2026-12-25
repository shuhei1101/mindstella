// 画面のストーリーを、URL の search を持つメモリの履歴のルーターの中で、実際のアプリと同じく記録・コメント・編集・スレッドの取得を待ってから描く
import type { ReactElement } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";

import { parsePreviewSearch, parseSearchString, stringifySearchString } from "@/shared/core/preview-search";
import { prefetchPreview } from "@/shared/hooks/preview-queries";

type InStoryRouterProps = {
  /** 開く URL（`/?tab=decisions` など） */
  path: string;
  /** ルートの中に描く画面 */
  screen: () => ReactElement;
};

export const InStoryRouter = ({ path, screen }: InStoryRouterProps) => {
  const queryClient = useQueryClient();
  const rootRoute = createRootRoute();
  const indexRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", validateSearch: parsePreviewSearch, loader: () => prefetchPreview(queryClient), component: screen });
  const router = createRouter({ routeTree: rootRoute.addChildren([indexRoute]), history: createMemoryHistory({ initialEntries: [path] }), parseSearch: parseSearchString, stringifySearch: stringifySearchString });
  return <RouterProvider router={router} />;
};
