// 単体テストで描く部品を MantineProvider で包む（Mantine の部品は Provider の外では描けない）
import { MantineProvider } from "@mantine/core";
import type { ReactNode } from "react";

type TestProvidersProps = { children: ReactNode };

/** テストの環境（`env="test"`）で遷移とポータルを止め、描く要素の並びを変えないよう CSS 変数・全体のクラスの style 要素を差し込まずに描く */
export const TestProviders = ({ children }: TestProvidersProps) => (
  <MantineProvider env="test" withCssVariables={false} withGlobalClasses={false}>
    {children}
  </MantineProvider>
);
