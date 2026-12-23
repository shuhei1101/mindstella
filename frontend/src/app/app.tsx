// MantineProvider・QueryClientProvider・ConfirmDialogProvider と RouterProvider を組み、モーダルの背面に inert を付ける部品とツールチップを置き、サーバーの配信では書き換えの通知へつなぐ
import { MantineProvider } from "@mantine/core";
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { useEffect, useLayoutEffect } from "react";

import type { createAppRouter } from "@/app/router";
import { connectEvents } from "@/shared/adapters/events-client";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";
import { ModalBackgroundInert } from "@/shared/components/modal-background-inert";
import { TooltipLayer } from "@/shared/components/tooltip-layer";
import { installReloadLog } from "@/shared/adapters/reload-log";
import { isEmbedded } from "@/shared/core/embedded";
import { watchEscapeState } from "@/shared/core/escape-overlays";
import { useThemeStore } from "@/shared/stores/theme-store";
import { voiceLogContext } from "@/shared/stores/voice-store";
import { cssVariablesResolver, theme } from "@/shared/styles/theme";

export const App = ({ queryClient, router }: { queryClient: QueryClient; router: ReturnType<typeof createAppRouter> }) => {
  const colorScheme = useThemeStore((state) => state.theme);
  // 確認ダイアログなどのモーダルの処理（`useEffect` で登録する）より先に、Esc を押した時点を記録する
  useLayoutEffect(() => watchEscapeState(), []);
  // 配る書き出しは書き換えの通知と読み込み直しの記録を持たない
  useEffect(() => (isEmbedded() ? undefined : connectEvents(queryClient)), [queryClient]);
  useEffect(() => (isEmbedded() ? undefined : installReloadLog(voiceLogContext)), []);
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} forceColorScheme={colorScheme}>
      <ModalBackgroundInert />
      <TooltipLayer />
      <QueryClientProvider client={queryClient}>
        <ConfirmDialogProvider>
          <RouterProvider router={router} />
        </ConfirmDialogProvider>
      </QueryClientProvider>
    </MantineProvider>
  );
};
