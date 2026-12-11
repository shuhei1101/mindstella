// ローカルルールのペイン。トップバーのボタンで右のペイン（詳細パネルと同じ場所・幅）に開き、詳細パネルと同じ見出し（← →・タイトル・本文とコメントのタブ・編集する・全画面表示・閉じる）で CLAUDE.md の本文とコメントを切り替える
import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { useEffect, useRef, useState, type Ref } from "react";

import { DetailComments, DetailReviewComments } from "@/features/detail/detail-panel/components/detail-comments";
import { HistoryButton, TabSwitch } from "@/features/detail/detail-panel/components/detail-header";
import { LocalRuleField } from "@/features/settings/local-rule/components/local-rule-field";
import { useLocalRule } from "@/features/settings/local-rule/use-local-rule";
import { useConfirmDialog } from "@/shared/components/confirm-dialog";
import { CopyPathButton } from "@/shared/components/copy-path-button";
import { Icon } from "@/shared/components/icon";
import { clampWidth, PanelResizer } from "@/shared/components/panel-resizer";
import { PendingMark } from "@/shared/components/pending-mark";
import { Button } from "@/shared/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/shared/components/ui/dialog";
import type { ReviewItem } from "@/shared/core/comments";
import { LOCAL_RULE_TARGET, type PendingMarkKind } from "@/shared/core/edits";
import { cn } from "@/shared/lib/cn";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecords } from "@/shared/hooks/use-records";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { currentDetailWidth, DETAIL_PANEL_WIDTH, detailPanelMax, usePanelWidthStore } from "@/shared/stores/panel-width-store";

export type LocalRulePanelProps = { onClose: () => void };

/** ローカルルールのペインのタブ（関連は持たない） */
type LocalRuleTab = "main" | "comments";

const LOCAL_RULE_TABS = ["main", "comments"] as const;

/** 適用していない本文の入力があるままペインを閉じるときの確認 */
const DISCARD_CONFIRM = { title: "適用していない入力を破棄しますか", confirmText: "入力を破棄", variant: "destructive" } as const;

/** 全画面を閉じた後にフォーカスを戻す、ペインの見出しの「全画面表示」のボタン */
const FULL_BUTTON_SELECTOR = 'button[aria-label="全画面表示"]';

/** 閉じた後にフォーカスを戻す、トップバーのローカルルールのボタン */
const RULE_BUTTON_SELECTOR = 'header button[aria-label^="ローカルルール（CLAUDE.md"]';

const NO_ITEMS: readonly ReviewItem[] = [];

type ContentProps = {
  full: boolean;
  tab: LocalRuleTab;
  onTab: (tab: LocalRuleTab) => void;
  editing: boolean;
  onEditingChange: (editing: boolean) => void;
  onDirtyChange: (dirty: boolean) => void;
  /** 入力中の本文。ペインと全画面で同じ値を使用し、行き来しても残す */
  draft: string | null;
  onDraftChange: (draft: string | null) => void;
  onToggleFull: () => void;
  onClose: () => void;
  /** 見出しのタイトルの要素（開いたときにフォーカスを移す） */
  headingRef?: Ref<HTMLHeadingElement>;
};

type HeaderProps = Pick<ContentProps, "full" | "tab" | "onTab" | "editing" | "onEditingChange" | "onToggleFull" | "onClose" | "headingRef"> & { pending: PendingMarkKind | null; commentCount: number; /** CLAUDE.md の絶対パス（読み込む前は null） */ path: string | null };

/** 見出し。詳細パネルの見出しと同じ並び（タイトル・本文とコメントの切り替え・編集する・パスのコピー・← →・全画面表示・閉じる） */
const LocalRuleHeader = ({ full, tab, onTab, editing, onEditingChange, onToggleFull, onClose, headingRef, pending, commentCount, path }: HeaderProps) => {
  const { canBack, canForward, backItem, forwardItem } = usePreviewSearch();
  const fullLabel = full ? "元の大きさに戻す" : "全画面表示";
  return (
    <div className="@container border-b border-border-soft">
      <div className="flex items-center gap-1 p-2">
        <Icon name="rule" className="size-4 flex-none" />
        <h2 ref={headingRef} tabIndex={-1} className="m-0 min-w-0 flex-1 truncate text-small font-medium focus-visible:outline-none">
          CLAUDE.md
        </h2>
        {pending === null ? null : <PendingMark kind={pending} compact />}
        {/* 閉じるボタンを除くボタンの並び。収まらないときはこの中だけを横にスクロールさせる（詳細パネルの見出しと同じ） */}
        <div className="flex min-w-0 shrink items-center gap-1 overflow-x-auto">
          {editing ? null : <TabSwitch tab={tab} onTab={(next) => { if (next !== "related") onTab(next); }} comments commentCount={commentCount} keys={LOCAL_RULE_TABS} />}
          <Button
            variant="ghost"
            size="icon"
            className={cn("flex-none", editing && "bg-tab-selected")}
            aria-pressed={editing}
            aria-label="編集する"
            title={editing ? "編集を終える" : "編集する"}
            onClick={() => {
              onTab("main");
              onEditingChange(!editing);
            }}
          >
            <Icon name="edit" />
          </Button>
          {path === null ? null : <CopyPathButton path={path} label="パスをコピー" />}
          <HistoryButton label="前の項目へ戻る" disabledTitle="前の項目はありません" enabled={canBack} onMove={backItem}>
            ←
          </HistoryButton>
          <HistoryButton label="次の項目へ進む" disabledTitle="次の項目はありません" enabled={canForward} onMove={forwardItem}>
            →
          </HistoryButton>
          <Button variant="ghost" size="icon" aria-label={fullLabel} title={fullLabel} className="flex-none max-md:hidden" onClick={onToggleFull}>
            <Icon name={full ? "shrink" : "expand"} />
          </Button>
        </div>
        {full ? null : (
          <Button variant="ghost" size="icon" className="flex-none" aria-label="ローカルルールを閉じる" onClick={onClose}>
            <Icon name="x" />
          </Button>
        )}
      </div>
    </div>
  );
};

/** 見出しと、選んだタブの中身。ペインと全画面が共通で使用する */
const LocalRuleContent = ({ onDirtyChange, draft, onDraftChange, ...header }: ContentProps) => {
  const { tab, editing, onEditingChange } = header;
  const localRule = useLocalRule();
  const { index } = useRecords();
  const { openItem, setDiff } = usePreviewSearch();
  const comments = useQuery(commentsQuery());
  const items = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? NO_ITEMS) : NO_ITEMS;
  const scroller = useRef<HTMLDivElement>(null);
  return (
    <>
      <LocalRuleHeader {...header} pending={localRule.staged === null ? null : localRule.blocked === null ? "pending" : "blocked"} commentCount={items.filter((item) => item.target === LOCAL_RULE_TARGET).length} path={localRule.path} />
      <div ref={scroller} className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3">
        {localRule.failed ? (
          <p role="alert" className="m-0 flex items-start gap-1 text-small text-destructive">
            <Icon name="alert" className="size-4 flex-none" />
            CLAUDE.md を読み込めませんでした。ペインを閉じて、もう一度開いてください。
          </p>
        ) : null}
        {tab === "comments" && index !== null ? (
          <DetailReviewComments id={LOCAL_RULE_TARGET} index={index} titles={(target) => index.byId.get(target)?.item.title ?? null} changeSets={(set) => index.data.changes.sets.find((one) => one.id === set)?.summary ?? null} onOpenItem={openItem} onOpenChangeSet={setDiff} />
        ) : localRule.loaded ? (
          <LocalRuleField {...localRule} editing={editing} onLeave={() => { onEditingChange(false); }} onDirtyChange={onDirtyChange} draft={draft} onDraftChange={onDraftChange} />
        ) : null}
      </div>
      {editing ? null : <DetailComments id={LOCAL_RULE_TARGET} scroller={() => scroller.current} />}
    </>
  );
};

export const LocalRulePanel = ({ onClose }: LocalRulePanelProps) => {
  const storedDetail = usePanelWidthStore((state) => state.detailWidth);
  const setDetailWidth = usePanelWidthStore((state) => state.setDetailWidth);
  const commitDetailWidth = usePanelWidthStore((state) => state.commitDetailWidth);
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);
  const viewport = useViewportWidth();
  const max = detailPanelMax(viewport);
  const width = clampWidth(currentDetailWidth({ detailWidth: storedDetail }), DETAIL_PANEL_WIDTH.min, max);
  const heading = useRef<HTMLHeadingElement>(null);
  const confirm = useConfirmDialog();
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<LocalRuleTab>("main");
  const [editing, setEditing] = useState(false);
  const [full, setFull] = useState(false);
  // 入力中の本文。ペインと全画面で中身を別々に描くため、ここで持って両方へ渡す
  const [draft, setDraft] = useState<string | null>(null);
  const pane = useRef<HTMLElement>(null);
  // 全画面を閉じたか（閉じ終えたらペインの「全画面表示」のボタンへフォーカスを戻す）
  const leavingFull = useRef(false);
  // 閉じるボタンで閉じたか（閉じ終えたときにトップバーのボタンへフォーカスを戻す）
  const closing = useRef(false);
  // 適用していない入力があるまま rule の無い URL へ移る（閉じる・項目を開く・戻る）なら破棄してよいかを確認し、再読み込み・タブを閉じるときはブラウザの離脱の確認を出す
  useBlocker({
    shouldBlockFn: async ({ next }) => {
      if (!dirty || "rule" in next.search) return false;
      const blocked = !(await confirm(DISCARD_CONFIRM));
      if (blocked) closing.current = false;
      return blocked;
    },
    enableBeforeUnload: dirty,
  });
  // 開いたときに見出しへフォーカスを移し（トップバーが画面の外へ動かないよう、スクロールさせない）、前に出す
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    bringToFront("detail");
    return () => {
      if (closing.current) document.querySelector<HTMLElement>(RULE_BUTTON_SELECTOR)?.focus();
    };
  }, [bringToFront]);
  // 全画面の中身は閉じると消え、ペインの見出しを描き直すため、描き直した「全画面表示」のボタンへフォーカスを戻す
  useEffect(() => {
    if (full || !leavingFull.current) return;
    leavingFull.current = false;
    pane.current?.querySelector<HTMLElement>(FULL_BUTTON_SELECTOR)?.focus();
  }, [full]);
  const content = (isFull: boolean) => (
    <LocalRuleContent
      full={isFull}
      tab={tab}
      onTab={setTab}
      editing={editing}
      onEditingChange={setEditing}
      onDirtyChange={setDirty}
      draft={draft}
      onDraftChange={setDraft}
      onToggleFull={() => {
        if (isFull) leavingFull.current = true;
        setFull(!isFull);
      }}
      onClose={() => {
        closing.current = true;
        onClose();
      }}
      {...(isFull ? {} : { headingRef: heading })}
    />
  );
  return (
    <aside
      ref={pane}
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
      {full ? null : content(false)}
      {full ? (
        <Dialog
          open
          onOpenChange={(open) => {
            if (open) return;
            leavingFull.current = true;
            setFull(false);
          }}
        >
          <DialogContent finalFocus={() => pane.current?.querySelector<HTMLElement>(FULL_BUTTON_SELECTOR) ?? true} className="flex size-9/10 max-w-none flex-col p-0">
            <DialogTitle className="sr-only">CLAUDE.md</DialogTitle>
            {content(true)}
          </DialogContent>
        </Dialog>
      ) : null}
    </aside>
  );
};
