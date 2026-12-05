// QueryClientProvider・ConfirmDialogProvider と RouterProvider を組み、サーバーの配信では書き換えの通知しへつなぐ
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { useEffect } from "react";

import type { createAppRouter } from "@/app/router";
import { connectEvents } from "@/shared/adapters/events-client";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";
import { installReloadLog } from "@/shared/adapters/reload-log";
import { isEmbedded } from "@/shared/core/embedded";
import { voiceLogContext } from "@/shared/stores/voice-store";

export const App = ({ queryClient, router }: { queryClient: QueryClient; router: ReturnType<typeof createAppRouter> }) => {
  // 配る書き出しは書き換えの通知と読み込み直しの記録を持たない
  useEffect(() => (isEmbedded() ? undefined : connectEvents(queryClient)), [queryClient]);
  useEffect(() => (isEmbedded() ? undefined : installReloadLog(voiceLogContext)), []);
  return (
    <QueryClientProvider client={queryClient}>
      <ConfirmDialogProvider>
        <RouterProvider router={router} />
      </ConfirmDialogProvider>
    </QueryClientProvider>
  );
};
