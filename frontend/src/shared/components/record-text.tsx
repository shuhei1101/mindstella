// 記録の文字を描き、記録にある項目の ID・スレッドの ID を、押せない場所ではリンク、押す要素の中ではマーカーにする部品
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { TermTip } from "@/shared/components/term-tip";
import { hashWith } from "@/shared/core/body-links";
import { isReturnedFocus, markFocusReturned } from "@/shared/core/focus-targets";
import { findRecordIds, type LookupRecordId, type RecordIdTarget } from "@/shared/core/record-ids";
import { KIND_KEYS, KIND_SPECS } from "@/shared/core/kinds";
import { type Item } from "@/shared/core/records";
import type { TermTipEntry } from "@/shared/core/term-tips";
import { isTouchInput } from "@/shared/lib/pointer-input";

import classes from "./record-text.module.css";

/** `link` は押せない場所、`marker` は押す要素の中（カード・行・検索の結果） */
type RecordTextMode = "link" | "marker";

export type RecordTextProps = {
  text: string;
  mode: RecordTextMode;
  lookup: LookupRecordId;
  /** `link` の ID を押したとき */
  onOpen?: (id: string) => void;
  /** `marker` のとき、行の中の ID の説明を描く要素の id。使用する側が行のボタンの `aria-describedby` に指定する */
  descriptionId?: string;
  /** `marker` で偽のとき、乗せたときも行のボタンにフォーカスしたときも ID のツールチップを出さない（下線と説明は描く） */
  tooltip?: boolean;
};

/** Esc を自分で受ける、ボタンのツールチップ */
const BUTTON_TOOLTIP = '[data-tooltip-layer][data-escape="own"]';

/** 日本語の変換中のキーに付く番号（`isComposing` が偽で届くブラウザがある） */
const COMPOSING_KEY_CODE = 229;

/** 押す要素の中のマーカーのフォーカスを受ける祖先（行のボタン・検索の結果の `option`・リンク） */
const MARKER_HOST = "button, [role='option'], a, .mdmark-view-card";

/** 読み上げの説明の文（タイトル・ID・種類・状態） */
const describeTarget = (target: RecordIdTarget): string => [`${target.title}（${target.id}）`, target.kindLabel, target.status].filter((value) => value !== undefined).join(" ");

/** スレッドの状態の名前から状態を戻す */
const THREAD_STATUS_OF: Readonly<Record<string, "open" | "closed">> = { オープン: "open", クローズ: "closed" };

/** ID の中身を、部品『本文のマーカーのツールチップ』の種類 `item`・`thread` の 1 件にする（種類の名前が記録の種類に無いときは出さない） */
const tipEntryOf = (target: RecordIdTarget): TermTipEntry | null => {
  if (target.kind === "thread") return { kind: "thread", id: target.id, title: target.title, status: target.status === undefined ? undefined : THREAD_STATUS_OF[target.status] };
  const itemKind = KIND_KEYS.find((kind) => KIND_SPECS[kind].label === target.kindLabel);
  if (itemKind === undefined) return null;
  const item: Item = { id: target.id, title: target.title, created: "", updated: "", ...(target.status === undefined ? {} : { status: target.status }) };
  return { kind: "item", itemKind, item };
};

/** 表示した契機。`hover` はポインター（押下で移ったフォーカスを含む）、`focus` はキーボードのフォーカス */
type TipCause = "hover" | "focus";

type ShownTip = { anchor: HTMLElement; entry: TermTipEntry; by: TipCause };

/** フォーカスを受けた要素から、表示した契機を決める */
const focusCause = (element: Element | null): TipCause => (element?.matches(":focus-visible") === true ? "focus" : "hover");

export const RecordText = ({ text, mode, lookup, onOpen, descriptionId, tooltip = true }: RecordTextProps) => {
  const found = useMemo(() => findRecordIds({ text, lookup }), [text, lookup]);
  const [tip, setTip] = useState<ShownTip | null>(null);
  const firstMarker = useRef<HTMLSpanElement>(null);

  const show = ({ anchor, target, by }: { anchor: HTMLElement; target: RecordIdTarget; by: TipCause }): void => {
    // 指で押したときはツールチップを出さず、1 回の押下で開く
    if (isTouchInput()) return;
    if (mode === "marker" && !tooltip) return;
    const entry = tipEntryOf(target);
    setTip(entry === null ? null : { anchor, entry, by });
  };
  const hide = (): void => {
    setTip(null);
  };
  // キーボードのフォーカスで出している間は、ポインターの動きで差し替えず、閉じない
  const keptByFocus = tip?.by === "focus";
  const onPointerEnter = ({ anchor, target }: { anchor: HTMLElement; target: RecordIdTarget }): void => {
    if (!keptByFocus) show({ anchor, target, by: "hover" });
  };
  const onPointerLeave = (): void => {
    if (!keptByFocus) hide();
  };

  // マーカーはフォーカスを受けないため、行のボタン（検索の結果は option、ボードは <mdmark-view> のカード）にフォーカスしたとき、行の中の最初の ID のツールチップを出す
  // ボードのカードの中身は描いた後に <mdmark-view> のカードへ移るため、フォーカスは document で受け、受けた要素がマーカーを含むかで判定する
  const firstTarget = found[0]?.target ?? null;
  useEffect(() => {
    const marker = firstMarker.current;
    if (mode !== "marker" || !tooltip || marker === null || firstTarget === null) return undefined;
    // 行の中に記録の文字が並ぶとき（カードのタイトルと関係する項目のタイトル）は、行の最初のマーカーを持つものだけが出す
    const isHost = (element: EventTarget | null): boolean =>
      element instanceof Element && element.matches(MARKER_HOST) && element.querySelector("[data-record-id]") === marker;
    const showFirst = (host: Element | null): void => {
      const entry = tipEntryOf(firstTarget);
      setTip(entry === null ? null : { anchor: marker, entry, by: focusCause(host) });
    };
    const onFocusIn = (event: FocusEvent): void => {
      if (isHost(event.target) && !isReturnedFocus(document.activeElement)) showFirst(document.activeElement);
    };
    const onFocusOut = (event: FocusEvent): void => {
      if (isHost(event.target)) setTip(null);
    };
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    // 描く前にフォーカスを受けていた行のボタンにも出す
    if (isHost(document.activeElement) && !isReturnedFocus(document.activeElement)) showFirst(document.activeElement);
    return () => {
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
    };
  }, [mode, tooltip, firstTarget]);

  // 出している間の Esc は、パネル・ドロワー・モーダル・入力欄より先に受けて、ツールチップのみを閉じる
  const shown = tip !== null;
  useEffect(() => {
    if (!shown) return undefined;
    const onKeyDown = (event: KeyboardEvent): void => {
      // eslint-disable-next-line @typescript-eslint/no-deprecated -- 変換中の Esc が isComposing: false で届くブラウザは、keyCode でのみ判定できる
      if (event.key !== "Escape" || event.isComposing || event.keyCode === COMPOSING_KEY_CODE) return;
      if (document.querySelector(BUTTON_TOOLTIP) !== null) return;
      event.preventDefault();
      event.stopPropagation();
      setTip(null);
      // 描き直しても、同じフォーカスのまま再び出さない
      markFocusReturned();
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => { window.removeEventListener("keydown", onKeyDown, true); };
  }, [shown]);

  const parts: ReactNode[] = [];
  let last = 0;
  for (const [position, { start, end, target }] of found.entries()) {
    if (start > last) parts.push(<Fragment key={`t${String(last)}`}>{text.slice(last, start)}</Fragment>);
    const key = `${String(start)}:${target.id}`;
    const label = text.slice(start, end);
    if (mode === "link") {
      parts.push(
        <a
          key={key}
          href={hashWith({ id: target.id, heading: null })}
          data-record-id={target.id}
          className={classes.idLink}
          onMouseEnter={(event) => {
            onPointerEnter({ anchor: event.currentTarget, target });
          }}
          onMouseLeave={onPointerLeave}
          onFocus={(event) => {
            if (!isReturnedFocus(event.currentTarget)) show({ anchor: event.currentTarget, target, by: focusCause(event.currentTarget) });
          }}
          onBlur={hide}
          onClick={(event) => {
            event.preventDefault();
            hide();
            onOpen?.(target.id);
          }}
        >
          {label}
        </a>,
      );
    } else {
      parts.push(
        // マーカーはフォーカスを受けず、キーボードでは行のボタンを押す。押下はポインターでボタンの外部のマーカーを押したときだけ受ける
        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
        <span
          key={key}
          ref={position === 0 ? firstMarker : undefined}
          data-record-id={target.id}
          className={classes.idText}
          onMouseEnter={(event) => {
            onPointerEnter({ anchor: event.currentTarget, target });
          }}
          onMouseLeave={onPointerLeave}
          onClick={(event) => {
            // マーカーはボタンの ::after より上にあるため、ボタンの外部のマーカー（カードの関係する項目の行）を押したときはカードのタイトルのボタンを押したことにする（先頭のお気に入りの星は押さない）
            if (event.currentTarget.closest(MARKER_HOST) !== null) return;
            const card = event.currentTarget.closest("[data-card]");
            (card?.querySelector<HTMLElement>("button[data-id]") ?? card?.querySelector<HTMLElement>(MARKER_HOST))?.click();
          }}
        >
          {label}
        </span>,
      );
    }
    last = end;
  }
  if (last < text.length) parts.push(<Fragment key={`t${String(last)}`}>{text.slice(last)}</Fragment>);

  return (
    <>
      {parts}
      {mode === "marker" && descriptionId !== undefined ? (
        <span id={descriptionId} hidden>
          {found.map(({ target }) => describeTarget(target)).join("、")}
        </span>
      ) : null}
      {tip === null ? null : <TermTip entries={[tip.entry]} anchor={tip.anchor} on={{ open: (id) => onOpen?.(id), close: hide }} />}
    </>
  );
};
