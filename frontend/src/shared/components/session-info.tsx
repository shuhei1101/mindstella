// MindStella のセッションの状態のアイコンと、押すと開く情報。アイコンは 4 つの状態と、状態を取得できない間を形状で分ける
import { Popover, Progress } from "@mantine/core";
import { useRef, useState, type ReactNode } from "react";

import { CopyPathButton } from "@/shared/components/copy-path-button";
import { Icon, type IconName } from "@/shared/components/icon";
import { formatElapsedMinutes, formatJst } from "@/shared/core/format";

import classes from "./session-info.module.css";

/** セッションの状態。`unknown` は、サーバーにつながらず状態を取得できない間 */
export type SessionActivity = "working" | "background" | "idle" | "stopped" | "unknown";

/** 1 つの期間の利用枠。`resetsAt` は、リセットの時刻が無ければ `null` */
type UsageWindow = { percent: number; resetsAt: string | null };

/** 情報の中身。`null` は、取得できない値か、該当するものが無い値 */
export type SessionInfoData = {
  /** コンテキスト。`limit` と `percent` は、上限を取得できなければ `null` */
  context: { percent: number | null; used: number; limit: number | null } | null;
  /** 利用枠。`loading` は取得中 */
  usage: "loading" | { fiveHour: UsageWindow | null; weekly: UsageWindow | null };
  model: string | null;
  effort: string | null;
  account: string | null;
  /** 今の作業。作業をしていなければ `null`。`startedAt` は、始めた時刻を取得できなければ `null` */
  work: { startedAt: string | null } | null;
  /** 動作中のセッションの tmux の名前と、つなぐコマンド。動作中のセッションが無ければ `null` */
  tmux: { name: string; command: string } | null;
};

const ACTIVITIES = {
  working: { label: "作業中", icon: "spin" },
  background: { label: "バックグラウンド待ち", icon: "waiting" },
  idle: { label: "待機", icon: "keyboard" },
  stopped: { label: "停止", icon: "power-off" },
  unknown: { label: "状態を取得できません", icon: "unknown" },
} as const satisfies Record<SessionActivity, { label: string; icon: IconName }>;

const COPY_FAILED_TEXT = "コマンドをコピーできませんでした。下のコマンドを選んでコピーしてください。";

const numberFormat = new Intl.NumberFormat("ja-JP");

const ActivityIcon = ({ activity }: { activity: SessionActivity }) => <Icon name={ACTIVITIES[activity].icon} className={activity === "working" ? classes.spin : undefined} />;

/** 状態を取得できない間の情報。直前に取得した値を残すと、今の値と誤認するため、どの値も出さない */
const UNKNOWN_INFO: SessionInfoData = { context: null, usage: { fiveHour: null, weekly: null }, model: null, effort: null, account: null, work: null, tmux: null };

/** 値の代わりに出す文 */
const Absent = ({ children }: { children: ReactNode }) => <span className={classes.absent}>{children}</span>;

const UNAVAILABLE_TEXT = "取得できません";
const UNAVAILABLE = <Absent>{UNAVAILABLE_TEXT}</Absent>;

/** 割合のバーを持つ値。割合が `null` のときは、割合の代わりに `absent` を出す。`live` は、値が替わったことを読み上げるか */
const Meter = ({ label, percent, prefix = "", detail, absent = UNAVAILABLE, live = false }: { label: string; percent: number | null; prefix?: string; detail: string; absent?: ReactNode; live?: boolean }) => (
  <div className={classes.meter}>
    <dt className={classes.meterLabel}>{label}</dt>
    <dd className={classes.meterValue}><span role={live ? "status" : undefined}>{percent === null ? absent : <>{prefix}<span className={classes.percent}>{percent}%</span></>}</span></dd>
    <dd className={classes.meterBody}>
      {/* 値が無い間も高さを保ち、取得した後に下の行を動かさない */}
      <Progress value={percent ?? 0} size="sm" transitionDuration={0} color="var(--mantine-color-mark)" aria-label={`${label}の使用率`} aria-hidden={percent === null || undefined} />
      <span className={classes.detail}>{detail}</span>
    </dd>
  </div>
);

const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className={classes.row}>
    <dt className={classes.rowLabel}>{label}</dt>
    <dd className={classes.rowValue}>{children}</dd>
  </div>
);

const UsageMeter = ({ label, usage }: { label: string; usage: "loading" | UsageWindow | null }) => {
  const usageWindow = usage === "loading" ? null : usage;
  return <Meter live label={label} percent={usageWindow?.percent ?? null} detail={usageWindow === null || usageWindow.resetsAt === null ? "" : `${formatJst(usageWindow.resetsAt)} にリセット`} absent={usage === "loading" ? <Absent>取得中</Absent> : UNAVAILABLE} />;
};

/** 今の作業の開始時刻と経過時間。作業をしていない場合と、時刻を取得できない場合を分ける */
const Work = ({ work, unknown, now }: { work: SessionInfoData["work"]; unknown: boolean; now: Date }) => {
  if (unknown) return UNAVAILABLE;
  if (work === null) return <Absent>作業していません</Absent>;
  if (work.startedAt === null) return UNAVAILABLE;
  return `${formatJst(work.startedAt)} 開始・${formatElapsedMinutes({ from: work.startedAt, now })}`;
};

/** コンテキストの補足。上限を取得できなければ、使用量のみを出す */
const contextDetail = (context: SessionInfoData["context"]): string => {
  if (context === null) return "";
  const used = `使用量 ${numberFormat.format(context.used)}`;
  return context.limit === null ? used : `${used}・上限 ${numberFormat.format(context.limit)}`;
};

type SessionInfoProps = {
  activity: SessionActivity;
  info: SessionInfoData;
  /** 経過時間を求める今の時刻 */
  now: Date;
};

/** 情報の中身。開閉は `SessionInfoControl` が持つ */
export const SessionInfo = ({ activity, info, now }: SessionInfoProps) => {
  const unknown = activity === "unknown";
  const { context, usage, model, effort, account, work, tmux } = unknown ? UNKNOWN_INFO : info;
  return (
    <div className={classes.info}>
      <p className={classes.heading}>
        <ActivityIcon activity={activity} />
        {ACTIVITIES[activity].label}
      </p>
      <dl className={classes.list}>
        <Row label="今の作業"><Work work={work} unknown={unknown} now={now} /></Row>
        <Row label="モデル">{model ?? UNAVAILABLE}</Row>
        <Row label="エフォート">{effort ?? UNAVAILABLE}</Row>
        <Row label="アカウント">{account ?? UNAVAILABLE}</Row>
        <Row label="tmux">
          {tmux === null ? <Absent>{unknown ? UNAVAILABLE_TEXT : "動作中のセッションはありません"}</Absent> : (
            <>
              <span className={classes.tmuxName}>{tmux.name}</span>
              <CopyPathButton path={tmux.command} label="tmux のコマンドをコピー" failedText={COPY_FAILED_TEXT} nested className={classes.copy} />
            </>
          )}
        </Row>
      </dl>
      <dl className={`${classes.list} ${classes.meters}`}>
        <Meter label="コンテキスト" percent={context?.percent ?? null} prefix="上限の " detail={contextDetail(context)} />
        <UsageMeter label="5 時間の利用枠" usage={usage === "loading" ? usage : usage.fiveHour} />
        <UsageMeter label="週間の利用枠" usage={usage === "loading" ? usage : usage.weekly} />
      </dl>
    </div>
  );
};

/** 開いた時点で中へフォーカスを移し、キーボードと読み上げで続けて確認できるようにする */
const focusOnOpen = (node: HTMLDivElement | null): void => {
  node?.focus({ preventScroll: true });
};

type SessionInfoControlProps = SessionInfoProps & {
  className?: string;
  /** 情報を開いた時点で真、閉じた時点で偽を指定して呼ぶ。使用する側が、時刻の更新と取得を、開いている間に限定する */
  onOpenChange?: (open: boolean) => void;
};

/** トップバーの状態のアイコン。押すと、今の画面に重ねて情報を開く */
export const SessionInfoControl = ({ className, onOpenChange, ...info }: SessionInfoControlProps) => {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const changeOpen = (next: boolean): void => {
    setOpen(next);
    onOpenChange?.(next);
  };
  const name = `セッションの状態: ${ACTIVITIES[info.activity].label}`;
  return (
    // Esc で閉じたら、アイコンへフォーカスを戻す（Mantine の Esc の処理は、開いた時点でフォーカスを移した中身へ戻すため使用しない）
    <Popover opened={open} onChange={changeOpen} withRoles={false} returnFocus={false} closeOnEscape={false} position="bottom-start" width="21rem">
      <Popover.Target>
        <button ref={button} type="button" aria-label={name} data-tooltip={name} aria-haspopup="dialog" aria-expanded={open} data-activity={info.activity} className={`${classes.button} ${className ?? ""}`} onClick={() => { changeOpen(!open); }}>
          <ActivityIcon activity={info.activity} />
        </button>
      </Popover.Target>
      <Popover.Dropdown className={classes.dropdown}>
        {/* `closeOnEscape` を使用しないと Mantine が付けない目印。モーダルとパネルが、この中の Esc で閉じないようにする */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- 重ねた面の Esc を受ける */}
        <div
          role="dialog"
          aria-label="セッションの情報"
          tabIndex={-1}
          ref={focusOnOpen}
          data-mantine-escape-popover
          className={classes.panel}
          onKeyDown={(event) => {
            // 中に重ねた面（コピーできなかったときの表示）の Esc では閉じない
            if (event.key !== "Escape" || !(event.target instanceof Element) || event.target.closest("[data-mantine-escape-popover]") !== event.currentTarget) return;
            changeOpen(false);
            button.current?.focus();
          }}
        >
          <SessionInfo {...info} />
        </div>
      </Popover.Dropdown>
    </Popover>
  );
};
