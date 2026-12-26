// 表示の設定（画面設計『表示の設定.tsx』）。表示する種類とタブの並び順と差分のミニマップと本文の表とセクションの見せ方を、この端末だけの個人の上書きとして変える左のパネル
import { ActionIcon } from "@mantine/core";
import { useEffect, useRef, useState } from "react";

import { SettingsPanel } from "@/features/settings/display-settings/components/settings-panel";
import { SettingsConfirmDialog } from "@/features/settings/display-settings/settings-confirm-dialog";
import { LeftPanel } from "@/shared/components/left-panel";
import { Icon } from "@/shared/components/icon";
import { appliedCount } from "@/shared/core/claude-md";
import { displayDefaults, overrideNames, resetPrefs } from "@/shared/core/display";
import { isEmbedded } from "@/shared/core/embedded";
import type { BodyView } from "@/shared/core/markdown-decorate";
import { KIND_KEYS, type Kind } from "@/shared/core/kinds";
import { isDefaultTabOrder, orderedTabs, type MovableTab } from "@/shared/core/tab-order";
import { useClaudeMdList } from "@/shared/hooks/use-claude-md";
import { useEscapeLayer } from "@/shared/hooks/use-escape-close";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useRecords } from "@/shared/hooks/use-records";
import { useVisibleKinds } from "@/shared/hooks/use-visible-kinds";
import { markDisplaySaved, useDisplayMessage } from "@/shared/stores/display-notice-store";
import { readPrefs, usePointerCoarse, usePrefs, writePrefs } from "@/shared/stores/prefs-store";
import { useThemeStore } from "@/shared/stores/theme-store";

import classes from "./display-settings-panel.module.css";

/** 本文の見せ方の項目 → 端末の保存領域のキーと、上書きにする値 */
const BODY_VIEW_PREFS = { fold: "sectionFold" } as const satisfies Record<keyof BodyView, string>;

/** 端末の保存領域に書き込めるか */
const storageWorks = (): boolean => {
  try {
    const key = "mindmap-preview-probe";
    localStorage.setItem(key, "1");
    localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
};

export const DisplaySettingsPanel = () => {
  const { setPanel, openList } = usePreviewSearch();
  // 配る書き出しは「ワークスペースの既定にする」と「設定を編集する」を出さない
  const embedded = isEmbedded();
  const { rawIndex } = useRecords();
  const { files } = useClaudeMdList();
  const prefs = usePrefs();
  const pointerCoarse = usePointerCoarse();
  const visible = useVisibleKinds();
  const clearTheme = useThemeStore((state) => state.clearTheme);
  const message = useDisplayMessage();
  const [confirming, setConfirming] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const body = useRef<HTMLDivElement>(null);
  // 開いたときに見出しへフォーカスを移す（パネルが Esc を受ける）
  useEffect(() => {
    heading.current?.focus();
  }, []);
  const defaults = displayDefaults(rawIndex?.data.settings.display);
  const visibleKinds = KIND_KEYS.filter((kind) => visible.has(kind));
  const themeOverride = (readPrefs() as Record<string, unknown>)["theme"];
  // 資料の件数はタブと同じく外部の資料を除き、外部の資料は「外部」の行に出す
  const external = rawIndex?.data.docs.filter((item) => item.external !== undefined).length ?? 0;
  const kindCounts = Object.fromEntries(KIND_KEYS.map((kind) => [kind, rawIndex?.data[kind].length ?? 0])) as Record<Kind, number>;
  const counts: Record<MovableTab, number> = { ...kindCounts, docs: kindCounts.docs - external, external, "claude-md": appliedCount(files) };
  const bodyView: BodyView = { fold: prefs.sectionFold !== false };
  const close = (): void => {
    setPanel(undefined);
  };
  useEscapeLayer({ layer: "left", onEscape: close });
  return (
    <>
      <div data-scrim aria-hidden="true" className={classes.scrim} onClick={close} />
      <LeftPanel
        opener="display"
        as="section"
        role="dialog"
        aria-modal="true"
        aria-label="表示の設定"
        className={classes.panel}
      >
        <div className={classes.header}>
          <h2 ref={heading} tabIndex={-1} className={classes.title}>
            表示の設定
          </h2>
          <ActionIcon variant="subtle" aria-label="表示の設定を閉じる" data-tooltip="閉じる（Esc）" aria-keyshortcuts="Escape" onClick={close}>
            <Icon name="x" />
          </ActionIcon>
        </div>
        <div ref={body} className={classes.body}>
          <SettingsPanel
            visibleKinds={visibleKinds}
            defaultKinds={defaults.kinds}
            counts={counts}
            tabOrder={orderedTabs(prefs.tabOrder)}
            // 既定の並びに戻したときは上書きを削除する
            onTabOrderChange={(order) => { writePrefs({ tabOrder: isDefaultTabOrder(order) ? null : order }); }}
            overrides={overrideNames({ prefs, theme: themeOverride === "light" || themeOverride === "dark" ? themeOverride : null })}
            canSave={!embedded}
            message={message}
            storageAvailable={storageWorks()}
            minimap={prefs.minimap !== false}
            bodyView={bodyView}
            focusAfterAdd={prefs.focusAfterAdd ?? "auto"}
            pointerCoarse={pointerCoarse}
            // 自動は上書きを削除し、入力欄へ戻す・戻さないだけを上書きとして残す
            onFocusAfterAddChange={(value) => { writePrefs({ focusAfterAdd: value === "auto" ? null : value }); }}
            singleKeyShortcuts={prefs.singleKeyShortcuts !== false}
            // 使用する（既定）は上書きを削除し、使用しないだけを上書きとして残す
            onSingleKeyShortcutsChange={(value) => { writePrefs({ singleKeyShortcuts: value ? null : false }); }}
            favoritesFirst={prefs.favoritesFirst !== false}
            // 先頭に並べる（既定）は上書きを削除し、並べないだけを上書きとして残す
            onFavoritesFirstChange={(value) => { writePrefs({ favoritesFirst: value ? null : false }); }}
            favoritesOnly={prefs.favoritesOnly === true}
            onFavoritesOnlyChange={(value) => { writePrefs({ favoritesOnly: value ? true : null }); }}
            onKindsChange={(kinds) => { writePrefs({ kinds }); }}
            onReset={() => {
              writePrefs(resetPrefs(readPrefs()));
              clearTheme();
            }}
            onSaveDefault={() => { setConfirming(true); }}
            onClose={close}
            onMinimapChange={(shown) => { writePrefs({ minimap: shown ? null : false }); }}
            onBodyViewChange={({ key, value }) => {
              writePrefs({ [BODY_VIEW_PREFS[key]]: value ? null : value });
            }}
            onWorkspace={embedded ? undefined : () => {
              // 設定の画面は本文の区画を置き換えるので、パネルを閉じて移る（履歴に追加する）
              openList({ tab: "settings", patch: {} });
            }}
          />
        </div>
      </LeftPanel>
      <SettingsConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        from={{ visibleKinds: defaults.kinds }}
        to={{ visibleKinds }}
        onSaved={markDisplaySaved}
        // 保存すると、ボタンの代わりに既定と同じ旨の文を描く
        returnFocusTo={() => ["button", "p"].map((tag) => body.current?.querySelector<HTMLElement>(`[data-part="save"] ${tag}`) ?? null)}
      />
    </>
  );
};
