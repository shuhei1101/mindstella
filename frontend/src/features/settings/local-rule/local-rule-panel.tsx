// ローカルルールのペイン。トップバーのボタンで右のペイン（詳細パネルと同じ場所・幅）に開き、CLAUDE.md の本文の表示と編集を持つ
import { useEffect, useRef } from "react";

import { LocalRuleField } from "@/features/settings/local-rule/components/local-rule-field";
import { useLocalRule } from "@/features/settings/local-rule/use-local-rule";
import { Icon } from "@/shared/components/icon";
import { clampWidth, PanelResizer } from "@/shared/components/panel-resizer";
import { PendingMark } from "@/shared/components/pending-mark";
import { Button } from "@/shared/components/ui/button";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { currentDetailWidth, DETAIL_PANEL_WIDTH, detailPanelMax, usePanelWidthStore } from "@/shared/stores/panel-width-store";

export type LocalRulePanelProps = { onClose: () => void };

export const LocalRulePanel = ({ onClose }: LocalRulePanelProps) => {
  const localRule = useLocalRule();
  const storedDetail = usePanelWidthStore((state) => state.detailWidth);
  const setDetailWidth = usePanelWidthStore((state) => state.setDetailWidth);
  const commitDetailWidth = usePanelWidthStore((state) => state.commitDetailWidth);
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);
  const viewport = useViewportWidth();
  const max = detailPanelMax(viewport);
  const width = clampWidth(currentDetailWidth({ detailWidth: storedDetail }), DETAIL_PANEL_WIDTH.min, max);
  const heading = useRef<HTMLHeadingElement>(null);
  // 開いたときに見出しへフォーカスを移し（トップバーが画面の外へ動かないよう、スクロールさせない）、前に出す
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    bringToFront("detail");
  }, [bringToFront]);
  return (
    <aside
      aria-label="ローカルルール"
      style={{ width }}
      className="relative flex min-h-0 flex-none flex-col border-l border-border bg-card max-lg:fixed max-lg:inset-0 max-lg:z-30 max-lg:w-full!"
    >
      <PanelResizer
        side="left"
        width={width}
        min={DETAIL_PANEL_WIDTH.min}
        max={max}
        step={DETAIL_PANEL_WIDTH.step}
        label="ローカルルールのペインの幅"
        onChange={(next) => {
          bringToFront("detail");
          setDetailWidth(next);
        }}
        onCommit={commitDetailWidth}
      />
      <div className="flex items-center gap-2 border-b border-border px-3 py-2">
        <Icon name="rule" className="size-4 flex-none" />
        <h2 ref={heading} tabIndex={-1} className="m-0 min-w-0 flex-1 truncate text-body font-medium focus-visible:outline-none">
          CLAUDE.md
        </h2>
        {localRule.staged === null ? null : <PendingMark kind={localRule.blocked === null ? "pending" : "blocked"} />}
        <Button variant="ghost" size="icon" aria-label="ローカルルールを閉じる" onClick={onClose}>
          <Icon name="x" />
        </Button>
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3">
        {localRule.failed ? (
          <p role="alert" className="m-0 flex items-start gap-1 text-small text-destructive">
            <Icon name="alert" className="size-4 flex-none" />
            CLAUDE.md を読み込めませんでした。ペインを閉じて、もう一度開いてください。
          </p>
        ) : null}
        {localRule.loaded ? <LocalRuleField {...localRule} /> : null}
      </div>
    </aside>
  );
};
