// ストーリーの共通の準備: Mantine のテーマと画面全体のスタイル・モーダルの背面の inert・ツールチップ・MSW の handler・QueryClient
import { MantineProvider } from "@mantine/core";
import type { Preview } from "@storybook/react-vite";
import { QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { configure } from "storybook/test";

import { createQueryClient } from "@/app/query-client";
import { setMdmarkSettings } from "@/shared/adapters/libraries";
import { ConfirmDialogProvider } from "@/shared/components/confirm-dialog";
import { ModalBackgroundInert } from "@/shared/components/modal-background-inert";
import { TooltipLayer } from "@/shared/components/tooltip-layer";
import { useThemeStore } from "@/shared/stores/theme-store";
import { cssVariablesResolver, theme } from "@/shared/styles/theme";
import { worker } from "@/testing/msw/browser";
// index.css が layer の順を宣言するため、Mantine の CSS より先に読み込む
import "@/shared/styles/index.css";
import "@mantine/core/styles.layer.css";

/** 画面と同じテーマで、ライト / ダークの切り替えに合わせて描く */
const ThemedProvider = ({ children }: { children: ReactNode }) => {
  const colorScheme = useThemeStore((state) => state.theme);
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} forceColorScheme={colorScheme}>
      <ModalBackgroundInert />
      <TooltipLayer />
      {children}
    </MantineProvider>
  );
};

/**
 * ストーリーの操作（`play`）で使用する `findBy*`・`waitFor` の待ちの上限（ミリ秒）。
 * 負荷が高い間（1 コアあたりの負荷 5.5）に実測した最も長い待ち 3.5 秒の 10 倍を切り上げた値。変更する場合は、結合テストが `play` の終了を待つ `PLAY_TIMEOUT_MS` を再計算する
 */
const STORY_WAIT_TIMEOUT_MS = 40_000;
configure({ asyncUtilTimeout: STORY_WAIT_TIMEOUT_MS });

const preview: Preview = {
  loaders: [
    async () => {
      // 描画のライブラリを読み込む前に、Storybook の起動時に決めた mdmark の ref を引き渡す
      const ref = document.querySelector<HTMLMetaElement>('meta[name="mindstella-mdmark-ref"]')?.content;
      setMdmarkSettings({ settings: undefined, ref });
      await worker.start({ onUnhandledFrame: "bypass", quiet: true });
      return {};
    },
  ],
  decorators: [
    (Story) => (
      <ThemedProvider>
        <QueryClientProvider client={createQueryClient()}>
          <ConfirmDialogProvider>
            <Story />
          </ConfirmDialogProvider>
        </QueryClientProvider>
      </ThemedProvider>
    ),
  ],
};

export default preview;
