// PoC: ストーリーの共通の準備（Mantine の CSS と MantineProvider・MSW・QueryClient。index.css は読み込まない）
import "@mantine/core/styles.layer.css";
import "@/poc/global.css";

import { MantineProvider } from "@mantine/core";
import type { Preview } from "@storybook/react-vite";
import { QueryClientProvider } from "@tanstack/react-query";

import { createQueryClient } from "@/app/query-client";
import { ConfirmDialogProvider } from "@/poc/confirm-dialog";
import { cssVariablesResolver, theme } from "@/poc/theme";
import { setMdmarkSettings } from "@/shared/adapters/libraries";
import { useThemeStore } from "@/shared/stores/theme-store";
import { worker } from "@/testing/msw/browser";

const ThemedProviders = ({ children }: { children: React.ReactNode }) => {
  const currentTheme = useThemeStore((state) => state.theme);
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} forceColorScheme={currentTheme}>
      <QueryClientProvider client={createQueryClient()}>
        <ConfirmDialogProvider>{children}</ConfirmDialogProvider>
      </QueryClientProvider>
    </MantineProvider>
  );
};

const preview: Preview = {
  loaders: [
    async () => {
      const ref = document.querySelector<HTMLMetaElement>('meta[name="mindstella-mdmark-ref"]')?.content;
      setMdmarkSettings(undefined, ref);
      await worker.start({ onUnhandledFrame: "bypass", quiet: true });
      return {};
    },
  ],
  decorators: [
    (Story) => (
      <ThemedProviders>
        <Story />
      </ThemedProviders>
    ),
  ],
};

export default preview;
