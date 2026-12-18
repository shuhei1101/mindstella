// トップバー（部品設計『トップバー.tsx』）。題名・接続の状態・更新のボタン・検索の起点・変更履歴・ライト / ダーク・表示の設定・絞り込み・保存待ち・音声入力中の表示・コメントのボタンと、音声入力の通知のバー・画面を移るタブのバー・重なった ID の通知を出す
import { ActionIcon, Button, Popover, VisuallyHidden } from "@mantine/core";
import { type MouseEvent, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

import { BandFold } from "@/shared/components/band-fold";
import { DuplicateIdNotice } from "@/shared/components/duplicate-id-notice";
import { VoiceCancelDialog } from "@/shared/components/voice-cancel-dialog";
import { SessionStatusBanner, type SessionStatus } from "@/shared/components/session-status-banner";
import { Icon, type IconName } from "@/shared/components/icon";
import { formatElapsed } from "@/shared/core/voice";
import type { Connection } from "@/shared/stores/connection-store";
import type { Theme } from "@/shared/stores/theme-store";

import classes from "./topbar.module.css";

/** タブのバーの画面の識別子（URL の search params の `tab` と同じ値） */
export type TabKey = "overview" | "decisions" | "tasks" | "research" | "docs" | "external" | "terms" | "notes" | "logs";

/** 開いている画面（ワークスペースの設定を含む） */
type TopbarCurrent = TabKey | "settings";

/** タブのバーに並べる 1 つの画面 */
export type TopbarTab = {
  key: TabKey;
  label: string;
  icon: IconName;
  /** その種類の項目の件数（概要は持たない） */
  count?: number;
  /** 差分の表示の間、その種類に新規・変更・削除した項目があるか */
  marked?: boolean;
};

/** 音声入力中の入力欄 */
type TopbarVoice = { state: "recording" | "paused" | "transcribing"; label: string; elapsed: number };

/** トップバーの下の音声入力の通知し */
/** `restorable` は読み込み直した後に残っている録音、`orphan` は行き先が無くなった残っている録音（`orphan-transcribing` はその文字起こし中、`orphan-failed` はその文字起こしの失敗）、`orphan-result` はその文字起こしの結果（`result` を持つ）、`not-saved` は録音を端末に残せない、`playback-blocked` は録音中に動画・音声の再生を押した、`stalled` は録音中に音声が届かなくなった */
type TopbarVoiceNotice = { kind: "discarded" | "failed" | "restorable" | "orphan" | "orphan-transcribing" | "orphan-failed" | "orphan-result" | "not-saved" | "playback-blocked" | "stalled"; text: string; result?: string };

/** 変更履歴で選んだ時点 */
type DiffPoint = { name: string; sub: string };

export type TopbarProps = {
  title: string;
  tabs: TopbarTab[];
  current: TopbarCurrent;
  theme: Theme;
  connection?: Connection;
  /** 描いている記録を読み込んだ日時（`built_at`） */
  readAt?: string | null;
  diffPoint?: DiffPoint | null;
  comments?: boolean;
  commentCount?: number;
  commentsOpen?: boolean;
  commentsUnread?: boolean;
  settingsOpen?: boolean;
  filter?: boolean;
  filterCount?: number;
  filterOpen?: boolean;
  pending?: boolean;
  pendingCount?: number;
  pendingOpen?: boolean;
  pendingBlocked?: boolean;
  /** 書き換えの通知の反映を保留しているか（更新のボタンに点を出す） */
  stale?: boolean;
  /** 再接続して読み込み直している間 */
  refreshing?: boolean;
  /** 引き渡さないと更新のボタンを出さない */
  onRefresh?: () => void;
  /** 引き渡さないと音声入力中の表示を出さない */
  voice?: TopbarVoice | null;
  /** 引き渡さないと通知のバーを出さない */
  voiceNotice?: TopbarVoiceNotice | null;
  onNavigate?: (key: TopbarCurrent) => void;
  onOpenSearch?: () => void;
  onThemeChange?: (theme: Theme) => void;
  /** 引き渡さないと「変更履歴」を出さない */
  onOpenHistory?: () => void;
  /** 変更履歴の未読のまとまりの件数（0 のときは出さない） */
  historyUnread?: number;
  onToggleComments?: () => void;
  /** 引き渡さないと表示の設定のボタンを出さない */
  onToggleSettings?: () => void;
  /** ローカルルールのペインを開いているか */
  ruleOpen?: boolean;
  /** ローカルルールに保存待ちの編集があるか */
  ruleStaged?: boolean;
  /** ローカルルールのペインを開閉する。省くとボタンを出さない */
  onToggleRule?: () => void;
  onToggleFilter?: () => void;
  onTogglePending?: () => void;
  /** 音声入力中の表示とバーの「入力欄を開く」を押したとき */
  onOpenVoice?: () => void;
  onDismissVoiceNotice?: () => void;
  /** 行き先が無くなった残っている録音を文字起こしする */
  onTranscribeVoiceNotice?: () => void;
  /** 行き先が無くなった残っている録音を破棄する（確認のモーダルの後） */
  onDiscardVoiceNotice?: () => void;
  /** 文字起こしの結果をコピーする */
  onCopyVoiceNotice?: () => void;
  /** 重なった ID と種類の名前。空でなければ、タブのバーの下に重なった ID の通知を出す */
  duplicateIds?: { id: string; kind: string }[];
  onOpenDuplicate?: (id: string) => void;
  onCloseDuplicate?: () => void;
  /** MindStella のセッションの状態。running 以外なら、タブのバーの下・重なった ID の通知の上に状態のバーを出す */
  sessionStatus?: SessionStatus;
  /** 状態のバーの「再起動」を押したとき */
  onRestartSession?: () => void;
  /** 記録が無い警告の閉じるボタンを押したとき */
  onCloseSessionWarning?: () => void;
  /** 状態のバーの「開き直す」を押したとき */
  onReopenWorkspace?: () => void;
};

/** 件数の表示を揺らさない上限 */
const COUNT_CAP = 99;

/** 絞り込みのバッジが 2 桁に広がる条件の数 */
const FILTER_BADGE_WIDE_FROM = 10;

/** 件数の札の文字（99 を超えたら `99+`） */
const capped = (count: number): string => (count > COUNT_CAP ? `${String(COUNT_CAP)}+` : String(count));

/** UTC の ISO 8601 を JST の `MM/DD HH:mm` にする */
const formatJst = (iso: string): string => {
  const parts = new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const part = (type: Intl.DateTimeFormatPartTypes): string => parts.find((entry) => entry.type === type)?.value ?? "";
  return `${part("month")}/${part("day")} ${part("hour")}:${part("minute")}`;
};

/** 検索のキーの案内（macOS は ⌘K） */
const searchKey = (): string => (/Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘K" : "Ctrl+K");

/**
 * ホバーと :focus-visible で出すツールチップ。読み上げは親の aria-label が持つ。
 * トップバーの左側の要素は `start`（左端に統一して右へ伸ばす）、右側の要素は `end` にして画面の外へ出さない。
 * 上の余白（`pt-1.5`）でボタンとつなぎ、ポインタをツールチップへ動かしても消えない。Esc でトップバーの `data-tipsoff` が付くと隠す
 */
const Tip = ({ text, align = "end" }: { text: string; align?: "start" | "end" }) => (
  <span
    aria-hidden="true"
    data-align={align}
    className={classes.tip}
  >
    <span className={classes.tipText}>{text}</span>
  </span>
);

/** ボタンとツールチップを包む。ツールチップをボタンの外に配置し、ツールチップを押してもボタンが動かないようにする */
const WithTip = ({ text, align, className, children }: { text: string; align?: "start" | "end"; className?: string; children: ReactNode }) => (
  <span className={`${classes.withTip} ${className ?? ""}`}>
    {children}
    <Tip text={text} {...(align === undefined ? {} : { align })} />
  </span>
);

/** 幅で詰め方を切り替える条件 */
type Fit = {
  offline: boolean;
  diff: boolean;
  /** 件数の札が幅の広い中身（絞り込みのバッジ 2 桁・`99+`）を持つ */
  wide: boolean;
  pending: boolean;
  /** 更新のボタン・更新があります・音声入力中のどれかを出していて、狭い幅で詰める */
  crowded: boolean;
};

/** 画面を移るリンク。押したときは使用する側が移る */
const TabLink = ({
  tab,
  current,
  onNavigate,
}: {
  tab: { key: TopbarCurrent; label: string; icon: IconName; count?: number | undefined; marked?: boolean | undefined };
  current: TopbarCurrent;
  onNavigate: ((key: TopbarCurrent) => void) | undefined;
}) => {
  const selected = tab.key === current;
  const handleClick = (event: MouseEvent<HTMLAnchorElement>): void => {
    event.preventDefault();
    onNavigate?.(tab.key);
  };
  return (
    <a
      href={tab.key === "overview" ? "./" : `?tab=${tab.key}`}
      data-tab={tab.key}
      aria-current={selected ? "page" : undefined}
      onClick={handleClick}
      className={classes.tabLink}
    >
      <Icon name={tab.icon} />
      {tab.label}
      {tab.count === undefined ? null : <span className={classes.tabCount}>{tab.count}</span>}
      {tab.marked === true ? (
        <span className={classes.tabMark}>
          <VisuallyHidden>新規・変更・削除した項目があります</VisuallyHidden>
        </span>
      ) : null}
    </a>
  );
};

/** サーバーにつながらないときの表示。どの幅でもマーカーだけを出し、状態と読み込んだ日時は読み上げとツールチップに持つ */
const ConnectionNotice = ({ readAt }: { readAt: string | null }) => {
  const readAtText = readAt === null ? null : formatJst(readAt);
  const text = readAtText === null ? "サーバーにつながりません" : `サーバーにつながりません（${readAtText} に読んだ記録）`;
  return (
    <WithTip text={text} align="start">
    <span
      role="status"
      // 押せない表示だが、キーボードでもツールチップの状態と読み込んだ日時を確認されるようにフォーカスを受ける
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 状態の表示をツールチップで読み込むため
      tabIndex={0}
      className={`${classes.connection} ${classes.iconFit}`}
    >
      <Icon name="offline" className={classes.offlineIcon} />
      <VisuallyHidden>{text}</VisuallyHidden>
    </span>
    </WithTip>
  );
};

/** 更新のボタン。押すと書き換えの通知へ再接続して記録を読み込み直す。反映を保留している間は点を出す */
const RefreshButton = ({ stale, refreshing, onClick }: { stale: boolean; refreshing: boolean; onClick: () => void }) => {
  const text = stale ? "更新があります。最新の記録を読み込む" : "最新の記録を読み込む";
  return (
    <WithTip text={text} align="start">
    <button
      type="button"
      aria-label={text}
      aria-busy={refreshing}
      disabled={refreshing}
      onClick={onClick}
      className={`${classes.iconButton} ${classes.iconFit}`}
    >
      <Icon name={refreshing ? "spin" : "refresh"} className={refreshing ? classes.spin : undefined} />
      {stale ? <span aria-hidden="true" className={classes.staleDot} /> : null}
    </button>
    </WithTip>
  );
};

/** ツール名のマーカーと文字（押せない飾り） */
const Brand = () => (
  <span className={classes.brand}>
    <svg
      className={classes.brandMark}
      viewBox="0 0 32 32"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <circle cx="8" cy="16" r="4" />
      <path d="M12 16h5M17 16V7h5M17 16v9h5" />
      <circle cx="25" cy="7" r="2.6" />
      <circle cx="25" cy="25" r="2.6" />
    </svg>
    <span className={classes.brandName}>
      mindstella
    </span>
  </span>
);

/** 全体の検索の起点。虫眼鏡と、幅 901px 以上はキーの案内を出す */
const SearchButton = ({ onClick }: { onClick: (() => void) | undefined }) => (
  <WithTip text="すべての項目を検索" align="start">
  <button
    type="button"
    aria-label="すべての項目を検索"
    aria-keyshortcuts="Control+K Meta+K"
    onClick={onClick}
    className={`${classes.searchButton} ${classes.iconFit}`}
  >
    <Icon name="search" />
    <kbd className={classes.searchKey}>{searchKey()}</kbd>
  </button>
  </WithTip>
);

/** 「変更履歴」のボタン */
const HistoryButton = ({ active, unread, onClick }: { active: boolean; unread: number; onClick: () => void }) => (
  <WithTip text={active ? "変更履歴（過去の差分を表示中）" : "変更履歴"} align="start">
  <button
    type="button"
    aria-haspopup="dialog"
    aria-label={`${active ? "変更履歴（過去の差分を表示中）" : "変更履歴"}${unread > 0 ? `（未読 ${String(unread)} 件）` : ""}`}
    onClick={onClick}
    data-active={active || undefined}
    className={`${classes.historyButton} ${classes.iconFit}`}
  >
    <Icon name="history" />
    {active ? <span aria-hidden="true" className={classes.historyActive} /> : null}
    {unread > 0 ? (
      <span aria-hidden="true" className={classes.historyUnread}>
        {unread > 99 ? "99+" : unread}
      </span>
    ) : null}
  </button>
  </WithTip>
);

/** ローカルルール（CLAUDE.md）を右のペインに開くボタン。保存待ちの編集があれば点を付ける */
const RuleButton = ({ open, staged, onClick }: { open: boolean; staged: boolean; onClick: () => void }) => (
  <WithTip text="ローカルルール（CLAUDE.md）">
  <Button
    variant="subtle"
    aria-label={staged ? "ローカルルール（CLAUDE.md・保存待ちの編集あり）" : "ローカルルール（CLAUDE.md）"}
    aria-expanded={open}
    onClick={onClick}
    className={`${classes.panelButton} ${classes.ruleButton}`}
  >
    <Icon name="rule" />
    {staged ? <span aria-hidden="true" className={classes.ruleStaged} /> : null}
  </Button>
  </WithTip>
);

/** 表示の設定のボタン */
const SettingsButton = ({ open, onClick }: { open: boolean; onClick: () => void }) => (
  <WithTip text="表示の設定" className={classes.settingsTip}>
  <Button
    variant="subtle"
    aria-label="表示の設定"
    aria-expanded={open}
    onClick={onClick}
    className={`${classes.panelButton} ${classes.settingsButton}`}
  >
    <Icon name="sliders" />
  </Button>
  </WithTip>
);

/** 絞り込みのボタンと、値を選んでいる条件の数のバッジ */
const FilterButton = ({ count, open, onClick }: { count: number; open: boolean; onClick: (() => void) | undefined }) => (
  <WithTip text={count === 0 ? "絞り込み" : `絞り込み（${String(count)} つの条件）`}>
  <Button
    variant="subtle"
    aria-label={count === 0 ? "絞り込み" : `絞り込み（${String(count)} つの条件で絞り込み中）`}
    aria-expanded={open}
    onClick={onClick}
    className={classes.panelButton}
  >
    <Icon name="filter" />
    {count === 0 ? null : (
      <span
        aria-hidden="true"
        data-wide={count >= FILTER_BADGE_WIDE_FROM ? "" : undefined}
        className={`${classes.badge} ${classes.filterBadge}`}
      >
        {count}
      </span>
    )}
  </Button>
  </WithTip>
);

/** 保存待ちのボタン（重ねた紙のマーカー・「保存待ち」・件数） */
const PendingButton = ({
  count,
  open,
  blocked,
  onClick,
}: {
  count: number;
  open: boolean;
  blocked: boolean;
  onClick: (() => void) | undefined;
}) => (
  <WithTip text={blocked ? "保存待ち（書き込めない編集あり）" : "保存待ち"}>
  <Button
    variant="subtle"
    aria-label={`保存待ち（${String(count)} 件${blocked ? "・書き込めない編集あり" : ""}）`}
    aria-expanded={open}
    onClick={onClick}
    data-blocked={blocked || undefined}
    className={classes.panelButton}
  >
    <span className={classes.pendingIcon}>
      <Icon name={blocked ? "alert" : "layers"} />
    </span>
    <span
      data-wide={count > COUNT_CAP ? "" : undefined}
      className={`${classes.badge} ${classes.pendingBadge}`}
    >
      {capped(count)}
    </span>
  </Button>
  </WithTip>
);

/** コメントのボタン（吹き出しのマーカーと未読の点・「コメント」・件数） */
const CommentsButton = ({
  count,
  open,
  unread,
  onClick,
}: {
  count: number;
  open: boolean;
  unread: boolean;
  onClick: (() => void) | undefined;
}) => (
  <WithTip text={unread ? "コメント（未読あり）" : "コメント"}>
  <Button
    variant="subtle"
    aria-label={`コメント（${unread ? "未読あり・" : ""}レビュー中 ${String(count)} 件）`}
    aria-expanded={open}
    onClick={onClick}
    className={classes.panelButton}
  >
    <span className={classes.commentsIcon}>
      <Icon name="comment" />
      {unread ? (
        <span
          aria-hidden="true"
          className={classes.unreadDot}
        />
      ) : null}
    </span>
    <span
      data-wide={count > COUNT_CAP ? "" : undefined}
      data-empty={count === 0 || undefined}
      className={`${classes.badge} ${classes.commentsBadge}`}
    >
      {capped(count)}
    </span>
  </Button>
  </WithTip>
);

/** 音声入力中の表示の文言（ツールチップ・読み上げの名前） */
const VOICE_TEXT = {
  recording: { tip: (label: string) => `音声入力中: ${label}。押すと録音中の入力欄へ移動します`, name: (label: string) => `音声入力中（${label}）。録音中の入力欄へ移動` },
  paused: { tip: (label: string) => `一時停止中: ${label}。押すと録音中の入力欄へ移動します`, name: (label: string) => `一時停止中（${label}）。録音中の入力欄へ移動` },
  transcribing: { tip: (label: string) => `文字起こし中: ${label}。押すと入力欄へ移動します`, name: (label: string) => `文字起こし中（${label}）。入力欄へ移動` },
} as const satisfies Record<TopbarVoice["state"], { tip: (label: string) => string; name: (label: string) => string }>;

/** 音声入力中の表示（コメントのボタンの左隣）。押すと録音中の入力欄へ移る。一時停止の間は枠を戻し、一時停止のアイコンと止まった経過の時間を出す */
const VoiceButton = ({ voice, onClick }: { voice: TopbarVoice; onClick: (() => void) | undefined }) => {
  const text = VOICE_TEXT[voice.state];
  const transcribing = voice.state === "transcribing";
  return (
    <WithTip text={text.tip(voice.label)}>
    <button
      type="button"
      aria-label={text.name(voice.label)}
      onClick={onClick}
      data-state={voice.state}
      className={classes.voiceButton}
    >
      {voice.state === "recording" ? <Icon name="mic" className={classes.recordingIcon} /> : null}
      {voice.state === "paused" ? <Icon name="pause" /> : null}
      {transcribing ? <Icon name="spin" className={classes.transcribingIcon} /> : null}
      {transcribing ? null : (
        <span aria-hidden="true" className={classes.elapsed}>
          {formatElapsed(voice.elapsed)}
        </span>
      )}
    </button>
    </WithTip>
  );
};

/** トップバーの下の音声入力の通知のバー。× か「入力欄を開く」を押すまで残す。残っている録音の通知は扱うまで × を出さない */
const VoiceNoticeBand = ({ notice, onOpen, onDismiss, onTranscribe, onDiscard, onCopy }: { notice: TopbarVoiceNotice; onOpen: (() => void) | undefined; onDismiss: (() => void) | undefined; onTranscribe: (() => void) | undefined; onDiscard: (() => void) | undefined; onCopy: (() => void) | undefined }) => {
  const [confirming, setConfirming] = useState(false);
  const orphan = notice.kind === "orphan" || notice.kind === "orphan-transcribing" || notice.kind === "orphan-failed";
  const pending = notice.kind === "restorable" || notice.kind === "stalled" || orphan;
  const busy = notice.kind === "orphan-transcribing";
  return (
    <div className={classes.voiceNotice}>
      <Icon name={(pending && notice.kind !== "orphan-failed" && notice.kind !== "stalled") || notice.kind === "playback-blocked" ? "mic" : "alert"} className={(pending && notice.kind !== "orphan-failed" && notice.kind !== "stalled") || notice.kind === "playback-blocked" ? classes.noticeIcon : classes.noticeAlertIcon} />
      <BandFold role="status">{notice.text}</BandFold>
      {notice.kind === "orphan-result" && notice.result !== undefined ? (
        <span className={classes.result}>
          <span className={classes.resultText}>{notice.result}</span>
          <ActionIcon variant="subtle" className={classes.noticeAction} aria-label="文字起こしの結果をコピー" title="文字起こしの結果をコピー" onClick={onCopy}>
            <Icon name="copy" />
          </ActionIcon>
        </span>
      ) : null}
      {notice.kind === "failed" || notice.kind === "restorable" || notice.kind === "stalled" ? (
        <Button variant="default" className={classes.noticeAction} onClick={onOpen}>
          入力欄を開く
        </Button>
      ) : null}
      {orphan ? (
        <span className={classes.orphanActions}>
          <Button variant="default" disabled={busy} className={classes.discard} onClick={() => setConfirming(true)}>
            破棄
          </Button>
          <Button disabled={busy} aria-busy={busy} className={classes.transcribe} onClick={onTranscribe}>
            {busy ? <Icon name="spin" className={classes.spin} /> : null}
            {busy ? "文字起こし中" : "文字起こし"}
          </Button>
        </span>
      ) : null}
      {pending ? null : (
        <ActionIcon variant="subtle" className={classes.noticeAction} aria-label="閉じる" title="閉じる" onClick={onDismiss}>
          <Icon name="x" />
        </ActionIcon>
      )}
      <VoiceCancelDialog
        variant="discard"
        open={confirming}
        onOpenChange={setConfirming}
        onConfirm={() => {
          setConfirming(false);
          onDiscard?.();
        }}
      />
    </div>
  );
};

/** ライト / ダークの切り替え */
const ThemeButton = ({ theme, onChange }: { theme: Theme; onChange: ((theme: Theme) => void) | undefined }) => {
  const nextTheme: Theme = theme === "dark" ? "light" : "dark";
  return (
    // 狭い幅で詰めるときに縮められるよう、包む要素とボタンを flex-none にしない
    <WithTip text={theme === "dark" ? "ライトに切り替え" : "ダークに切り替え"} className={classes.themeTip}>
    <button
      type="button"
      data-theme={nextTheme}
      aria-label={theme === "dark" ? "ライトに切り替え" : "ダークに切り替え"}
      onClick={() => {
        onChange?.(nextTheme);
      }}
      className={`${classes.themeButton} ${classes.iconFit}`}
    >
      <Icon name={theme === "dark" ? "sun" : "moon"} />
    </button>
    </WithTip>
  );
};

/** 「その他」のボタンに取っておく幅（px）。アイコンと文字と余白の幅 */
const MORE_BUTTON_WIDTH = 96;

/**
 * バーの幅に収まるタブの数を求める。収まらないタブは「その他」のメニューへ回し、開いている画面のタブは必ずバーに残す
 * @returns バーに出すタブと、メニューへ回すタブ
 */
export const splitTabs = <T extends { key: string }>(tabs: readonly T[], widths: readonly number[], available: number, current: string): { shown: T[]; hidden: T[] } => {
  const total = widths.reduce((sum, width) => sum + width, 0);
  // 全てのタブが収まる: メニューを出さない
  if (total <= available) return { shown: [...tabs], hidden: [] };
  const room = available - MORE_BUTTON_WIDTH;
  let used = 0;
  let count = 0;
  for (const width of widths) {
    if (used + width > room) break;
    used += width;
    count += 1;
  }
  const shown = tabs.slice(0, count);
  const hidden = tabs.slice(count);
  const currentIndex = hidden.findIndex((tab) => tab.key === current);
  // 開いている画面のタブがメニュー側にある: バーの末尾のタブと入れ替えて、開いている画面のタブをバーに出す
  if (currentIndex >= 0 && shown.length > 0) {
    const [picked] = hidden.splice(currentIndex, 1);
    const last = shown.pop();
    if (picked !== undefined) shown.push(picked);
    if (last !== undefined) hidden.unshift(last);
  }
  return { shown, hidden };
};

/**
 * タブのバーに収まらない画面へのリンクを並べる「その他」。
 * 画面を移るリンクの並びのため、`menu` の役割を使わず、開閉のボタンとポップオーバーの中のリンクの一覧にする（Esc と外側の押下で閉じる）
 */
const MoreTabs = ({ tabs, current, active, onNavigate }: { tabs: TopbarTab[]; current: TopbarCurrent; active: boolean; onNavigate: ((key: TopbarCurrent) => void) | undefined }) => {
  const [opened, setOpened] = useState(false);
  return (
    <Popover opened={opened} onChange={setOpened} position="bottom-end" withinPortal shadow="lg">
      <Popover.Target>
        <button type="button" className={classes.tabMore} data-active={active ? "" : undefined} aria-expanded={opened} onClick={() => { setOpened((value) => !value); }}>
          <Icon name="more" />
          その他
          <VisuallyHidden>{`の画面（${String(tabs.length)} 件）`}</VisuallyHidden>
        </button>
      </Popover.Target>
      <Popover.Dropdown className={classes.moreDropdown}>
        <ul aria-label="その他の画面" className={classes.moreList}>
          {tabs.map((tab) => (
            <li key={tab.key}>
              <a
                href={`?tab=${tab.key}`}
                data-tab={tab.key}
                aria-current={tab.key === current ? "page" : undefined}
                className={classes.moreLink}
                onClick={(event: MouseEvent<HTMLAnchorElement>) => {
                  event.preventDefault();
                  setOpened(false);
                  onNavigate?.(tab.key);
                }}
              >
                <Icon name={tab.icon} />
                <span className={classes.moreLabel}>{tab.label}</span>
                {tab.count === undefined ? null : <span className={classes.tabCount}>{tab.count}</span>}
              </a>
            </li>
          ))}
        </ul>
      </Popover.Dropdown>
    </Popover>
  );
};

/** 画面を移るタブのバー。収まらないタブは末尾の「その他」のメニューにまとめる */
const TabBar = ({ tabs, current, onNavigate }: { tabs: TopbarTab[]; current: TopbarCurrent; onNavigate: ((key: TopbarCurrent) => void) | undefined }) => {
  const barRef = useRef<HTMLElement>(null);
  const measureRef = useRef<HTMLDivElement>(null);
  const [available, setAvailable] = useState<number | null>(null);
  const [widths, setWidths] = useState<number[]>([]);
  // バーの幅と、タブごとの幅（測る用の見えない並び）を測る
  useLayoutEffect(() => {
    const bar = barRef.current;
    const measure = measureRef.current;
    if (bar === null || measure === null) return undefined;
    const read = (): void => {
      const style = getComputedStyle(bar);
      setAvailable(bar.clientWidth - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight));
      const gap = Number.parseFloat(style.columnGap) || 0;
      setWidths([...measure.children].map((child) => (child as HTMLElement).offsetWidth + gap));
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(bar);
    return () => {
      observer.disconnect();
    };
  }, [tabs]);
  const { shown, hidden } = available === null || widths.length !== tabs.length ? { shown: tabs, hidden: [] } : splitTabs(tabs, widths, available, current);
  const hiddenCurrent = hidden.some((tab) => tab.key === current);
  return (
    <nav ref={barRef} aria-label="項目の種類" className={classes.tabBar}>
      {shown.map((tab) => (
        <TabLink key={tab.key} tab={tab} current={current} onNavigate={onNavigate} />
      ))}
      {hidden.length === 0 ? null : <MoreTabs tabs={hidden} current={current} active={hiddenCurrent} onNavigate={onNavigate} />}
      {/* タブごとの幅を測る見えない並び。読み上げとフォーカスの対象にしない */}
      <div ref={measureRef} aria-hidden="true" className={classes.tabMeasure}>
        {tabs.map((tab) => (
          <span key={tab.key} className={classes.tabLink}>
            <Icon name={tab.icon} />
            {tab.label}
            {tab.count === undefined ? null : <span className={classes.tabCount}>{tab.count}</span>}
          </span>
        ))}
      </div>
    </nav>
  );
};

/** 幅で詰め方を切り替える条件を引数から求める */
const fitOf = (props: TopbarProps): Fit => {
  const { connection = "online", diffPoint = null, comments = false, commentCount = 0, filter = false, filterCount = 0, pending = false, pendingCount = 0 } = props;
  const showPending = pending && pendingCount > 0;
  return {
    offline: connection === "offline",
    diff: diffPoint !== null,
    wide: (filter && filterCount >= FILTER_BADGE_WIDE_FROM) || (comments && commentCount > COUNT_CAP) || (showPending && pendingCount > COUNT_CAP),
    pending: showPending,
    crowded: props.onRefresh !== undefined || (props.voice ?? null) !== null || props.stale === true,
  };
};

/** 状態を受け取ったときだけ、MindStella のセッションの状態のバーを出す */
const SessionStatusSlot = ({ sessionStatus, onRestartSession, onCloseSessionWarning, onReopenWorkspace }: TopbarProps) => {
  if (sessionStatus === undefined) return null;
  return <SessionStatusBanner status={sessionStatus} {...(onRestartSession === undefined ? {} : { onRestart: onRestartSession })} {...(onReopenWorkspace === undefined ? {} : { onReopen: onReopenWorkspace })} {...(onCloseSessionWarning === undefined ? {} : { onClose: onCloseSessionWarning })} />;
};

export const Topbar = (props: TopbarProps) => {
  const {
    title,
    tabs,
    current,
    theme,
    readAt = null,
    diffPoint = null,
    comments = false,
    commentCount = 0,
    commentsOpen = false,
    commentsUnread = false,
    settingsOpen = false,
    filter = false,
    filterCount = 0,
    filterOpen = false,
    pendingCount = 0,
    pendingOpen = false,
    pendingBlocked = false,
    voice = null,
    voiceNotice = null,
    stale = false,
    refreshing = false,
    onRefresh,
    duplicateIds = [],
    onOpenHistory,
    onToggleSettings,
    ruleOpen = false,
    ruleStaged = false,
    onToggleRule,
  } = props;
  const fit = fitOf(props);
  // Esc でツールチップを隠し、ポインタが別の要素へ移るかフォーカスが動いたら戻す（WCAG 1.4.13 の Dismissible）
  const [tipsOff, setTipsOff] = useState(false);
  useEffect(() => {
    const hide = (event: globalThis.KeyboardEvent): void => {
      if (event.key === "Escape") setTipsOff(true);
    };
    const show = (): void => {
      setTipsOff(false);
    };
    document.addEventListener("keydown", hide);
    document.addEventListener("pointerover", show);
    document.addEventListener("focusin", show);
    return () => {
      document.removeEventListener("keydown", hide);
      document.removeEventListener("pointerover", show);
      document.removeEventListener("focusin", show);
    };
  }, []);
  return (
    <div>
      <header
        className={classes.header}
        data-tipsoff={tipsOff ? "" : undefined}
        data-offline={fit.offline || undefined}
        data-diff={fit.diff || undefined}
        data-wide={fit.wide || undefined}
        data-pending={fit.pending || undefined}
        data-crowded={fit.crowded || undefined}
        data-comments={comments || undefined}
      >
        <Brand />
        <span title={title} className={classes.title}>
          {/* eslint-disable-next-line no-restricted-syntax -- ワークスペースの題名で、記録の項目・スレッドの文字ではない */}
          {title}
        </span>
        <span className={classes.spacer} />
        {fit.offline ? <ConnectionNotice readAt={readAt} /> : null}
        {onRefresh === undefined ? null : <RefreshButton stale={stale} refreshing={refreshing} onClick={onRefresh} />}
        <SearchButton onClick={props.onOpenSearch} />
        {onOpenHistory === undefined ? null : <HistoryButton active={diffPoint !== null} unread={props.historyUnread ?? 0} onClick={onOpenHistory} />}
        {comments ? <span className={classes.spacer2} /> : null}
        {onToggleRule === undefined ? null : <RuleButton open={ruleOpen} staged={ruleStaged} onClick={onToggleRule} />}
        {onToggleSettings === undefined ? null : <SettingsButton open={settingsOpen} onClick={onToggleSettings} />}
        {filter ? <FilterButton count={filterCount} open={filterOpen} onClick={props.onToggleFilter} /> : null}
        {fit.pending ? (
          <PendingButton count={pendingCount} open={pendingOpen} blocked={pendingBlocked} onClick={props.onTogglePending} />
        ) : null}
        {voice === null ? null : <VoiceButton voice={voice} onClick={props.onOpenVoice} />}
        {comments ? (
          <CommentsButton count={commentCount} open={commentsOpen} unread={commentsUnread} onClick={props.onToggleComments} />
        ) : null}
        <ThemeButton theme={theme} onChange={props.onThemeChange} />
      </header>
      {voiceNotice === null ? null : <VoiceNoticeBand notice={voiceNotice} onOpen={props.onOpenVoice} onDismiss={props.onDismissVoiceNotice} onTranscribe={props.onTranscribeVoiceNotice} onDiscard={props.onDiscardVoiceNotice} onCopy={props.onCopyVoiceNotice} />}
      <TabBar tabs={tabs} current={current} onNavigate={props.onNavigate} />
      <SessionStatusSlot {...props} />
      <DuplicateIdNotice ids={duplicateIds} onOpen={props.onOpenDuplicate} onClose={props.onCloseDuplicate} />
    </div>
  );
};
