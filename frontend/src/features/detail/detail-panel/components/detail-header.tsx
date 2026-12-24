// 詳細の見出し（ID・確認済み・タブの切り替え・戻る・進む・編集・エクスポート・全画面・閉じる）。狭い幅では一覧の並びの位置を省き、閉じるボタン以外を横にスクロールさせる
import { ActionIcon, VisuallyHidden } from "@mantine/core";
import { useId, type ReactNode } from "react";

import type { DetailTab } from "@/shared/stores/prefs-store";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { CopyPathButton } from "@/shared/components/copy-path-button";
import { DocExportControl } from "@/shared/components/doc-export-menu";
import { FavoriteToggle } from "@/shared/components/favorite-toggle";
import { Icon, type IconName } from "@/shared/components/icon";
import { PendingMark } from "@/shared/components/pending-mark";
import { SiblingNav, type SiblingNavProps } from "@/shared/components/sibling-nav";
import type { PendingMarkKind } from "@/shared/core/edits";
import { useFavorites } from "@/shared/hooks/use-favorites";
import { usePreviewSearch } from "@/shared/hooks/use-preview-search";
import { useShortcut } from "@/shared/hooks/use-shortcut";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { bodyTextOf, docFormatOf, type Item, type RecordIndex } from "@/shared/core/records";

import classes from "./detail-header.module.css";

/** 見出しに出すタブの切り替え（本文の中のタブがスクロールで見えなくなった間だけ引き渡す） */
type HeaderTabSwitch = {
  tab: DetailTab;
  onTab: (tab: DetailTab) => void;
  /** コメントのタブを出すか（配る書き出しでは出さない） */
  comments: boolean;
  /** コメントのタブの件数。0 のときはバッジを描かない */
  commentCount: number;
  /** 出すタブ。省くと本文・関連・コメントの全て */
  keys?: readonly DetailTab[];
};

export type DetailHeaderProps = {
  item: Item;
  kind: Kind;
  index: RecordIndex;
  full: boolean;
  editable: boolean;
  editing: boolean;
  pending: PendingMarkKind | null;
  /** 本文の先頭のタイトルがスクロール領域の上へ隠れているか（隠れている間だけ見出しにタイトルを出す） */
  showTitle: boolean;
  /** 見出しのタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** 見出しのタイトルの中の ID のリンクを押したとき */
  onOpenRecord: (id: string) => void;
  onToggleEdit: () => void;
  onToggleFull: () => void;
  onClose: () => void;
  /** 元の画面の今の並び。null・引き渡さないとき（一覧から開いていないとき）は前後の項目へ移るボタンを描かず、キーも受けない */
  sibling?: SiblingNavProps | null;
  /** 本文の中のタブが見えなくなった間の切り替え。null のときは描かない */
  tabSwitch?: HeaderTabSwitch | null;
  /** 一覧で場所を表示する。null のときはボタンを描かない */
  locate?: HeaderLocate | null;
};

type ReasonButtonProps = {
  label: string;
  /** 押せない理由。null のときは押せる */
  reason: string | null;
  onPress: () => void;
  children: ReactNode;
};

/** 押せない間もフォーカスを受けて、理由をツールチップと読み上げの説明に出すボタン。フォーカスを受けるため、disabled 属性ではなく aria-disabled にする */
const ReasonButton = ({ label, reason, onPress, children }: ReasonButtonProps) => {
  const reasonId = useId();
  return (
    <>
      <ActionIcon
        variant="subtle"
        className={classes.unavailable}
        aria-label={label}
        aria-disabled={reason === null ? undefined : true}
        aria-describedby={reason === null ? undefined : reasonId}
        data-tooltip={reason ?? label}
        onClick={() => { if (reason === null) onPress(); }}
      >
        {children}
      </ActionIcon>
      {reason === null ? null : <VisuallyHidden id={reasonId}>{reason}</VisuallyHidden>}
    </>
  );
};

/** 詳細の履歴を戻る・進むボタン */
export const HistoryButton = ({ label, disabledTitle, enabled, onMove, children }: { label: string; disabledTitle: string; enabled: boolean; onMove: () => void; children: ReactNode }) => (
  <ReasonButton label={label} reason={enabled ? null : disabledTitle} onPress={onMove}>
    {children}
  </ReasonButton>
);

/** 一覧で場所を表示するボタン。`disabled` は押せない理由（null は押せる） */
export type HeaderLocate = { disabled: LocateDisabled | null; onLocate: () => void };

/** 一覧で場所を表示できない理由（`hidden` は表示しない種類、`filtered` は同じ画面の絞り込みで除外されている） */
type LocateDisabled = "hidden" | "filtered";

const LOCATE_LABEL = "一覧で場所を表示する";

/** 押せない理由ごとのツールチップ */
const LOCATE_DISABLED_TITLE: Record<LocateDisabled, string> = {
  hidden: "表示しない種類のため、一覧で場所を表示できません。",
  filtered: "絞り込みで一覧から除外されているため、一覧で場所を表示できません。",
};

/** 件数のバッジの文字の上限（超えたら `99+`） */
const COUNT_CAP = 99;

const TAB_BUTTONS: { key: DetailTab; label: string; icon: IconName }[] = [
  { key: "main", label: "本文", icon: "doc" },
  { key: "related", label: "関連", icon: "chain" },
  { key: "comments", label: "コメント", icon: "comment" },
];

/** 本文・関連・コメントのアイコンだけの切り替え。今のタブは押した状態 */
export const TabSwitch = ({ tab, onTab, comments, commentCount, keys }: HeaderTabSwitch) => (
  <div role="group" aria-label="詳細の表示" className={classes.tabs}>
    {TAB_BUTTONS.filter((entry) => (entry.key !== "comments" || comments) && (keys === undefined || keys.includes(entry.key))).map((entry) => {
      const count = entry.key === "comments" ? commentCount : 0;
      const label = count > 0 ? `${entry.label}（${String(count)} 件）` : entry.label;
      return (
        <ActionIcon key={entry.key} variant="subtle" className={classes.tab} aria-pressed={entry.key === tab} aria-label={label} data-tooltip={entry.label} onClick={() => { onTab(entry.key); }}>
          <Icon name={entry.icon} />
          {count > 0 ? (
            // 横にスクロールする並びの中で切れないよう、バッジはボタンの内側の右上に重ねる
            <span aria-hidden="true" className={classes.count}>
              {count > COUNT_CAP ? `${String(COUNT_CAP)}+` : count}
            </span>
          ) : null}
        </ActionIcon>
      );
    })}
  </div>
);

/** 一覧で場所を表示するボタン */
const LocateButton = ({ disabled, onLocate }: HeaderLocate) => (
  <ReasonButton label={LOCATE_LABEL} reason={disabled === null ? null : LOCATE_DISABLED_TITLE[disabled]} onPress={onLocate}>
    <Icon name="locate" />
  </ReasonButton>
);

/** 項目のファイルのパスのコピー。配る書き出しの記録は file_path を持たないため出さない */
const ItemCopyPath = ({ path }: { path: string | undefined }) => (path === undefined ? null : <CopyPathButton path={path} label="パスをコピー" />);

/** 一覧の並びの前後へ移る `k`・`j` を受け、受けている間だけボタンに添えるキーを返却する */
const useSiblingKeys = (sibling: SiblingNavProps | null): SiblingNavProps["keys"] => {
  const prevKey = useShortcut({ id: "item.prev", handler: () => sibling?.onPrev(), enabled: sibling !== null && sibling.position > 1 });
  const nextKey = useShortcut({ id: "item.next", handler: () => sibling?.onNext(), enabled: sibling !== null && sibling.position < sibling.total });
  return prevKey.active || nextKey.active ? { prev: prevKey.keys, next: nextKey.keys } : null;
};

export const DetailHeader = ({ item, kind, index, full, editable, editing, pending, showTitle, lookup, onOpenRecord, onToggleEdit, onToggleFull, onClose, sibling = null, tabSwitch = null, locate = null }: DetailHeaderProps) => {
  const { canBack, canForward, backItem, forwardItem } = usePreviewSearch();
  const siblingKeys = useSiblingKeys(sibling);
  const favorites = useFavorites();
  const format = docFormatOf({ item, state: index.data.external_docs?.[item.id] });
  const source = KIND_SPECS[kind].view.exportable && format === "md" && !editing ? bodyTextOf({ data: index.data, item }) : undefined;
  return (
    <div className={classes.header}>
      <div className={classes.headerRow}>
        <span className={classes.id}>{item.id}</span>
        {pending === null ? null : <PendingMark kind={pending} compact />}
        {/* 隠している間も場所は取ったままにし、ID を動かさない */}
        <span inert={!showTitle} title={item.title} data-hidden={!showTitle || undefined} className={classes.title}>
          <RecordText text={item.title} mode="link" lookup={lookup} onOpen={onOpenRecord} />
        </span>
        {/* 閉じるボタンを除くボタンの並び。収まらないときはこの中だけを横にスクロールさせる */}
        <div className={classes.actions}>
          {tabSwitch === null ? null : <TabSwitch {...tabSwitch} />}
          {locate === null ? null : <LocateButton {...locate} />}
          <FavoriteToggle title={item.title} on={favorites.ids.has(item.id)} disabled={favorites.disabled} onToggle={() => { favorites.toggle(item.id); }} className={classes.favoriteToggle} />
          {editable ? (
            <ActionIcon variant="subtle" className={classes.tab} aria-pressed={editing} aria-label="編集する" data-tooltip={editing ? "編集を終える" : "編集する"} onClick={onToggleEdit}>
              <Icon name="edit" />
            </ActionIcon>
          ) : null}
          {source === undefined ? null : <DocExportControl item={item} source={source} index={index} />}
          <ItemCopyPath path={item.file_path} />
          {sibling === null ? null : <SiblingNav {...sibling} keys={siblingKeys} />}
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
          <ActionIcon variant="subtle" className={classes.close} aria-label="詳細を閉じる" data-tooltip="閉じる（Esc）" aria-keyshortcuts="Escape" onClick={onClose}>
            <Icon name="x" />
          </ActionIcon>
        )}
      </div>
    </div>
  );
};
