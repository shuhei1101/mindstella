// ワークスペースルールのペイン。トップバーのボタンで右のペイン（詳細パネルと同じ場所・幅）に開き、詳細パネルと同じ見出し（← →・タイトル・本文とコメントのタブ・編集する・全画面表示・閉じる）で CLAUDE.md の本文とコメントを切り替える
import { ActionIcon } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { useEffect, useRef, useState, type Ref } from "react";

import { DetailComments, DetailReviewComments } from "@/features/detail/detail-panel/components/detail-comments";
import { HistoryButton, TabSwitch } from "@/features/detail/detail-panel/components/detail-header";
import { WorkspaceRuleField } from "@/features/settings/workspace-rule/components/workspace-rule-field";
import { useWorkspaceRule } from "@/features/settings/workspace-rule/use-workspace-rule";
import { useConfirmDialog } from "@/shared/components/confirm-dialog";
import { CopyPathButton } from "@/shared/components/copy-path-button";
import { Icon } from "@/shared/components/icon";
import { ModalFrame } from "@/shared/components/modal-frame";
import { clampWidth, PanelResizer } from "@/shared/components/panel-resizer";
import { PendingMark } from "@/shared/components/pending-mark";
import type { ReviewItem } from "@/shared/core/comments";
import { WORKSPACE_RULE_TARGET, type PendingMarkKind } from "@/shared/core/edits";
import { commentsQuery } from "@/shared/hooks/preview-queries";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecords } from "@/shared/hooks/use-records";
import { useViewportWidth } from "@/shared/hooks/use-viewport-width";
import { usePanelFrontStore } from "@/shared/stores/panel-front-store";
import { currentDetailWidth, DETAIL_PANEL_WIDTH, detailPanelMax, usePanelWidthStore } from "@/shared/stores/panel-width-store";

import classes from "./workspace-rule-panel.module.css";

/** ワークスペースルールのペインのタブ（関連は持たない） */
type WorkspaceRuleTab = "main" | "comments";

type WorkspaceRulePanelProps = {
  onClose: () => void;
  /** 選んだタブと、全画面で開いているか（トップバーからも選ぶため、使用する側が持つ） */
  view: { tab: WorkspaceRuleTab; full: boolean };
  onView: (view: { tab: WorkspaceRuleTab; full: boolean }) => void;
  /** コメントの一覧から開き、画面の幅によらず左のパネルより前に出すか */
  raised?: boolean;
  /** 後ろの画面として操作できなくするか */
  inert?: boolean;
};

const WORKSPACE_RULE_TABS = ["main", "comments"] as const;

/** 適用していない本文の入力があるままペインを閉じるときの確認 */
const DISCARD_CONFIRM = { title: "適用していない入力を破棄しますか", confirmText: "入力を破棄", variant: "destructive" } as const;

/** 全画面を閉じた後にフォーカスを戻す、ペインの見出しの「全画面表示」のボタン */
const FULL_BUTTON_SELECTOR = 'button[aria-label="全画面表示"]';

const NO_ITEMS: readonly ReviewItem[] = [];

type ContentProps = {
  full: boolean;
  tab: WorkspaceRuleTab;
  onTab: (tab: WorkspaceRuleTab) => void;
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
const WorkspaceRuleHeader = ({ full, tab, onTab, editing, onEditingChange, onToggleFull, onClose, headingRef, pending, commentCount, path }: HeaderProps) => {
  const { canBack, canForward, backItem, forwardItem } = usePreviewSearch();
  return (
    <div className={classes.header}>
      <div className={classes.headerRow}>
        <Icon name="rule" className={classes.icon} />
        <h2 ref={headingRef} tabIndex={-1} className={classes.title}>
          CLAUDE.md
        </h2>
        {pending === null ? null : <PendingMark kind={pending} compact />}
        {/* 閉じるボタンを除くボタンの並び。収まらないときはこの中だけを横にスクロールさせる（詳細パネルの見出しと同じ） */}
        <div className={classes.headerActions}>
          {editing ? null : <TabSwitch tab={tab} onTab={(next) => { if (next !== "related") onTab(next); }} comments commentCount={commentCount} keys={WORKSPACE_RULE_TABS} />}
          <ActionIcon
            variant="subtle"
            className={classes.editToggle}
            aria-pressed={editing}
            aria-label="編集する"
            data-tooltip={editing ? "編集を終える" : "編集する"}
            onClick={() => {
              onTab("main");
              onEditingChange(!editing);
            }}
          >
            <Icon name="edit" />
          </ActionIcon>
          {path === null ? null : <CopyPathButton path={path} label="パスをコピー" />}
          <HistoryButton label="前の項目へ戻る" disabledTitle="前の項目はありません" enabled={canBack} onMove={backItem}>
            ←
          </HistoryButton>
          <HistoryButton label="次の項目へ進む" disabledTitle="次の項目はありません" enabled={canForward} onMove={forwardItem}>
            →
          </HistoryButton>
          {full ? null : (
            <ActionIcon variant="subtle" aria-label="全画面表示" data-tooltip="全画面表示" className={classes.fullToggle} onClick={onToggleFull}>
              <Icon name="expand" />
            </ActionIcon>
          )}
        </div>
        {/* 右端のボタンは、狭い幅でも隠れないよう横にスクロールする並びの外に置く */}
        {full ? (
          <ActionIcon variant="subtle" className={classes.close} aria-label="元の大きさに戻す" data-tooltip="元の大きさに戻す（Esc）" aria-keyshortcuts="Escape" onClick={onToggleFull}>
            <Icon name="shrink" />
          </ActionIcon>
        ) : (
          <ActionIcon variant="subtle" className={classes.close} aria-label="ワークスペースルールを閉じる" data-tooltip="閉じる" onClick={onClose}>
            <Icon name="x" />
          </ActionIcon>
        )}
      </div>
    </div>
  );
};

/** 見出しと、選んだタブの中身。ペインと全画面が共通で使用する */
const WorkspaceRuleContent = ({ onDirtyChange, draft, onDraftChange, ...header }: ContentProps) => {
  const { full, tab, onEditingChange } = header;
  // 本文の入力を開いたまま「コメント」のタブを選んでいる間は、入力を残してコメントを出す
  const editing = header.editing && tab === "main";
  const screen = full ? "full" : "panel";
  const workspaceRule = useWorkspaceRule();
  const { index } = useRecords();
  const { openItem, setDiff } = usePreviewSearch();
  const comments = useQuery(commentsQuery());
  const items = comments.data?.status === 200 ? ((comments.data.data.items as unknown as ReviewItem[] | undefined) ?? NO_ITEMS) : NO_ITEMS;
  const scroller = useRef<HTMLDivElement>(null);
  return (
    <>
      <WorkspaceRuleHeader {...header} editing={editing} pending={workspaceRule.staged === null ? null : workspaceRule.blocked === null ? "pending" : "blocked"} commentCount={items.filter((item) => item.target === WORKSPACE_RULE_TARGET).length} path={workspaceRule.path} />
      <div ref={scroller} data-selection-scope tabIndex={-1} className={classes.body}>
        {workspaceRule.failed ? (
          <p role="alert" className={classes.error}>
            <Icon name="alert" className={classes.icon} />
            CLAUDE.md を読み込めませんでした。ペインを閉じて、もう一度開いてください。
          </p>
        ) : null}
        {tab === "comments" && index !== null ? (
          <DetailReviewComments id={WORKSPACE_RULE_TARGET} view={screen} index={index} titles={(target) => index.byId.get(target)?.item.title ?? null} changeSets={(set) => index.data.changes.sets.find((one) => one.id === set)?.summary ?? null} onOpenItem={(id) => { openItem({ id }); }} onOpenChangeSet={setDiff} />
        ) : workspaceRule.loaded ? (
          <WorkspaceRuleField {...workspaceRule} editing={editing} onLeave={() => { onEditingChange(false); }} onDirtyChange={onDirtyChange} draft={draft} onDraftChange={onDraftChange} />
        ) : null}
      </div>
      {editing ? null : <DetailComments id={WORKSPACE_RULE_TARGET} view={screen} scroller={() => scroller.current} />}
    </>
  );
};

export const WorkspaceRulePanel = ({ onClose, view, onView, raised = false, inert = false }: WorkspaceRulePanelProps) => {
  const { tab, full } = view;
  const storedDetail = usePanelWidthStore((state) => state.detailWidth);
  const setDetailWidth = usePanelWidthStore((state) => state.setDetailWidth);
  const commitDetailWidth = usePanelWidthStore((state) => state.commitDetailWidth);
  const front = usePanelFrontStore((state) => state.front === "detail");
  const bringToFront = usePanelFrontStore((state) => state.bringToFront);
  const viewport = useViewportWidth();
  const max = detailPanelMax(viewport);
  const width = clampWidth({ width: currentDetailWidth({ detailWidth: storedDetail }), min: DETAIL_PANEL_WIDTH.min, max });
  const heading = useRef<HTMLHeadingElement>(null);
  const confirm = useConfirmDialog();
  const [dirty, setDirty] = useState(false);
  const [editing, setEditing] = useState(false);
  // 入力中の本文。ペインと全画面で中身を別々に描くため、ここで持って両方へ渡す
  const [draft, setDraft] = useState<string | null>(null);
  const pane = useRef<HTMLElement>(null);
  // 適用していない入力があるまま rule の無い URL へ移る（閉じる・項目を開く・戻る）なら破棄してよいかを確認し、再読み込み・タブを閉じるときはブラウザの離脱の確認を出す
  useBlocker({
    shouldBlockFn: async ({ next }) => {
      if (!dirty || "rule" in next.search) return false;
      return !(await confirm(DISCARD_CONFIRM));
    },
    enableBeforeUnload: dirty,
  });
  // 開いたときと、開いたままコメントの一覧から開いたときに、見出しへフォーカスを移し（トップバーが画面の外へ動かないよう、スクロールさせない）、前に出す
  const wasRaised = useRef<boolean | null>(null);
  useEffect(() => {
    const previous = wasRaised.current;
    wasRaised.current = raised;
    if (previous !== null && (previous || !raised)) return;
    heading.current?.focus({ preventScroll: true });
    bringToFront("detail");
  }, [raised, bringToFront]);
  const content = (isFull: boolean) => (
    <WorkspaceRuleContent
      full={isFull}
      tab={tab}
      onTab={(next) => { onView({ tab: next, full }); }}
      editing={editing}
      onEditingChange={setEditing}
      onDirtyChange={setDirty}
      draft={draft}
      onDraftChange={setDraft}
      onToggleFull={() => {
        onView({ tab, full: !isFull });
      }}
      onClose={onClose}
      {...(isFull ? {} : { headingRef: heading })}
    />
  );
  return (
    <aside
      ref={pane}
      aria-label="ワークスペースルール"
      inert={inert}
      data-raised={raised || undefined}
      data-layer={raised ? (front ? "front" : "back") : undefined}
      style={{ width }}
      className={classes.panel}
      onPointerDownCapture={() => { bringToFront("detail"); }}
      onFocusCapture={() => { bringToFront("detail"); }}
    >
      <PanelResizer
        side="left"
        width={width}
        min={DETAIL_PANEL_WIDTH.min}
        max={max}
        step={DETAIL_PANEL_WIDTH.step}
        label="ワークスペースルールのペインの幅"
        onChange={(next) => {
          bringToFront("detail");
          setDetailWidth(next);
        }}
        onCommit={commitDetailWidth}
      />
      {full ? null : content(false)}
      {full ? (
        // 閉じるとペインの見出しを描き直すため、描き直した「全画面表示」のボタンへフォーカスを戻す。ボタンを出さない幅では見出しへ移す
        <ModalFrame
          title="CLAUDE.md"
          titleHidden
          contentClassName={classes.fullContent}
          modalProps={{ size: "90%" }}
          returnFocusTo={() => [pane.current?.querySelector<HTMLElement>(FULL_BUTTON_SELECTOR) ?? null, heading.current]}
          onClose={() => { onView({ tab, full: false }); }}
        >
          {content(true)}
        </ModalFrame>
      ) : null}
    </aside>
  );
};
