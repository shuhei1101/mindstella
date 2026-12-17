// PoC: Mantine の部品・CSS Modules・確認のモーダル・mdmark の本文・明暗の切り替えを 1 画面に並べる
import { Button, MantineProvider } from "@mantine/core";
import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

import { createQueryClient } from "@/app/query-client";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { BODY_VIEW_DEFAULT } from "@/shared/core/markdown-decorate";
import { useThemeStore } from "@/shared/stores/theme-store";

import { ConfirmDialogProvider, useConfirmDialog } from "./confirm-dialog";
import { POC_MARKDOWN } from "./poc-markdown";
import classes from "./probe.module.css";
import { cssVariablesResolver, theme } from "./theme";
import { VoiceCancelDialog } from "./voice-cancel-dialog";

const queryClient = createQueryClient();

const buttonsInBody = new URLSearchParams(window.location.search).has("buttons-in-body");

const PocScreen = () => {
  const currentTheme = useThemeStore((state) => state.theme);
  const setTheme = useThemeStore((state) => state.setTheme);
  const confirm = useConfirmDialog();
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [voiceResult, setVoiceResult] = useState("none");
  const [confirmResult, setConfirmResult] = useState("none");
  return (
    <main>
      <Button
        data-testid="theme-toggle"
        onClick={() => {
          setTheme(currentTheme === "dark" ? "light" : "dark");
        }}
      >
        明暗を切り替える
      </Button>
      <Button data-testid="probe" className={classes.probe}>
        CSS Modules の背景
      </Button>
      <div data-testid="bp" className={classes.bp}>
        ブレークポイントの確認
      </div>
      <Button
        data-testid="voice-open"
        onClick={() => {
          setVoiceOpen(true);
        }}
      >
        録音を取り消す…
      </Button>
      <output data-testid="voice-result">{voiceResult}</output>
      <Button
        data-testid="confirm-open"
        onClick={() => {
          void confirm({ title: "削除しますか", description: "この操作は取り消せません。", confirmText: "削除", variant: "destructive" }).then((value) => {
            setConfirmResult(String(value));
          });
        }}
      >
        確認を開く
      </Button>
      <output data-testid="confirm-result">{confirmResult}</output>
      <VoiceCancelDialog
        open={voiceOpen}
        buttonsInBody={buttonsInBody}
        onOpenChange={(open) => {
          setVoiceOpen(open);
          if (!open) setVoiceResult("cancel");
        }}
        onConfirm={() => {
          setVoiceOpen(false);
          setVoiceResult("confirm");
        }}
      />
      <div data-testid="poc-body" style={{ width: "min(720px, 100%)", padding: "16px" }}>
        <MarkdownBody source={POC_MARKDOWN} display={BODY_VIEW_DEFAULT} fold />
      </div>
    </main>
  );
};

export const PocApp = () => {
  const currentTheme = useThemeStore((state) => state.theme);
  return (
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} forceColorScheme={currentTheme}>
      <QueryClientProvider client={queryClient}>
        <ConfirmDialogProvider>
          <PocScreen />
        </ConfirmDialogProvider>
      </QueryClientProvider>
    </MantineProvider>
  );
};
