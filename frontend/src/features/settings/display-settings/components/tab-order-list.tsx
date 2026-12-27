// 表示する種類と、タブの並び順の一覧。行の右端のつまみをドラッグするか、つまみで ↑・↓・Home・End を押して並べ替える
import { ActionIcon, Checkbox, VisuallyHidden } from "@mantine/core";
import { useDrag, type UseDragState } from "@mantine/hooks";
import { useRef, useState, type KeyboardEvent } from "react";

import { Icon, type IconName } from "@/shared/components/icon";
import { isEmbedded } from "@/shared/core/embedded";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { moveTab, type MovableTab } from "@/shared/core/tab-order";

import classes from "./tab-order-list.module.css";

type TabOrderListProps = {
  order: readonly MovableTab[];
  visibleKinds: readonly Kind[];
  counts: Partial<Record<MovableTab, number>>;
  onToggleKind: (kind: Kind) => void;
  /** 並べ替えを確定したとき */
  onOrderChange: (order: MovableTab[]) => void;
};

type TabOrderRowProps = {
  tab: MovableTab;
  /** その種類を表示しているか（「外部」は資料を表示しているか） */
  checked: boolean;
  count: number | undefined;
  /** この行をドラッグしているか */
  dragging: boolean;
  onToggle: () => void;
  onDrag: (state: UseDragState) => void;
  onHandleKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => void;
};

/** ドラッグ中のタブと、離したときに確定する並び */
type Drag = { tab: MovableTab; order: readonly MovableTab[] };

/** 記録の種類ではないタブ（表示の切り替えを持たない）の名前・アイコン・表示の条件 */
const FIXED_TABS = {
  external: { label: "外部", icon: "link", hint: "資料と一緒に表示" },
  "claude-md": { label: "CLAUDE.md", icon: "rule", hint: "常に表示" },
} as const satisfies Record<Exclude<MovableTab, Kind>, { label: string; icon: IconName; hint: string }>;

const isFixed = (tab: MovableTab): tab is keyof typeof FIXED_TABS => tab in FIXED_TABS;

const labelOf = (tab: MovableTab): string => (isFixed(tab) ? FIXED_TABS[tab] : KIND_SPECS[tab]).label;

/** そのタブを表示しているか */
const isShown = ({ tab, visibleKinds }: { tab: MovableTab; visibleKinds: readonly Kind[] }): boolean => tab === "claude-md" || visibleKinds.includes(tab === "external" ? "docs" : tab);

/** つまみのツールチップ */
const HANDLE_TIP = "ドラッグか ↑・↓ キーで並べ替え";

/** 縦の位置に中心がいちばん近い行の位置 */
const rowIndexAt = ({ list, clientY }: { list: HTMLElement; clientY: number }): number => {
  const distances = [...list.children].map((row) => {
    const box = row.getBoundingClientRect();
    return Math.abs(clientY - (box.top + box.height / 2));
  });
  return distances.indexOf(Math.min(...distances));
};

/** 1 行。チェック・アイコン・名前・件数と、右端の並べ替えのつまみ */
const TabOrderRow = ({ tab, checked, count, dragging, onToggle, onDrag, onHandleKeyDown }: TabOrderRowProps) => {
  const { ref } = useDrag<HTMLButtonElement>(onDrag);
  return (
    <li data-part="kind" data-tab-row={tab} data-dragging={dragging ? true : undefined} className={classes.row}>
      {isFixed(tab) ? (
        <span className={classes.main}>
          <span className={classes.mark}>{checked ? <Icon name="check" /> : null}</span>
          <Icon name={FIXED_TABS[tab].icon} />
          <span className={classes.label}>{labelOf(tab)}</span>
          <span className={classes.hint}>{FIXED_TABS[tab].hint}</span>
          <span className={classes.count}>{count ?? ""}</span>
        </span>
      ) : (
        <label className={classes.main}>
          <Checkbox value={tab} checked={checked} onChange={onToggle} />
          <Icon name={KIND_SPECS[tab].view.icon} />
          <span data-part="label" className={classes.label}>{labelOf(tab)}</span>
          <span data-part="count" className={classes.count}>{count ?? ""}</span>
        </label>
      )}
      <ActionIcon ref={ref} variant="subtle" aria-label={`${labelOf(tab)}の並び順を変更`} data-tooltip={HANDLE_TIP} data-tooltip-side="top" className={classes.handle} onKeyDown={onHandleKeyDown}>
        <Icon name="grip" />
      </ActionIcon>
    </li>
  );
};

export const TabOrderList = ({ order, visibleKinds, counts, onToggleKind, onOrderChange }: TabOrderListProps) => {
  const list = useRef<HTMLUListElement>(null);
  const cancelDrag = useRef<(() => void) | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [status, setStatus] = useState("");
  // 配る書き出しは「CLAUDE.md」のタブを出さないため、行を除く（並びの中の位置は保つ）
  const listed = (tabs: readonly MovableTab[]): readonly MovableTab[] => (isEmbedded() ? tabs.filter((tab) => tab !== "claude-md") : tabs);
  const shown = drag?.order ?? order;

  const commit = ({ tab, next }: { tab: MovableTab; next: readonly MovableTab[] }): void => {
    if (next.join() === order.join()) return;
    onOrderChange([...next]);
    setStatus(`${labelOf(tab)}を ${String(listed(next).length)} 件中 ${String(listed(next).indexOf(tab) + 1)} 番目に移動しました`);
  };

  const onDrag = ({ tab, state: { xy, last, canceled, cancel } }: { tab: MovableTab; state: UseDragState }): void => {
    if (list.current === null) return;
    cancelDrag.current = last ? null : cancel;
    const next = moveTab({ order: shown, tab, to: rowIndexAt({ list: list.current, clientY: xy[1] }) });
    if (last) {
      if (!canceled) commit({ tab, next });
      setDrag(null);
      return;
    }
    setDrag({ tab, order: next });
  };

  const onHandleKeyDown = ({ event, tab }: { event: KeyboardEvent<HTMLButtonElement>; tab: MovableTab }): void => {
    if (drag !== null) {
      // ドラッグ中の Esc は、パネルを閉じずに並べ替えを取り消す。ほかのキーは受け付けない
      if (event.key === "Escape") {
        event.stopPropagation();
        cancelDrag.current?.();
        setDrag(null);
      }
      return;
    }
    const at = order.indexOf(tab);
    const to = { ArrowUp: at - 1, ArrowDown: at + 1, Home: 0, End: order.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    commit({ tab, next: moveTab({ order, tab, to }) });
  };

  return (
    <>
      <ul ref={list} className={classes.list} data-part="tab-order" data-dragging={drag === null ? undefined : true}>
        {listed(shown).map((tab) => (
          <TabOrderRow
            key={tab}
            tab={tab}
            checked={isShown({ tab, visibleKinds })}
            count={counts[tab]}
            dragging={drag?.tab === tab}
            onToggle={() => { if (!isFixed(tab)) onToggleKind(tab); }}
            onDrag={(state) => { onDrag({ tab, state }); }}
            onHandleKeyDown={(event) => { onHandleKeyDown({ event, tab }); }}
          />
        ))}
      </ul>
      <VisuallyHidden role="status">{status}</VisuallyHidden>
    </>
  );
};
