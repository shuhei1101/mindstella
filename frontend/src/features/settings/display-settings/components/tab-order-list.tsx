// 表示する種類と、タブの並び順の一覧。行の右端のつまみをドラッグするか、つまみで ↑・↓・Home・End を押して並べ替える
import { ActionIcon, Checkbox, Tooltip, VisuallyHidden } from "@mantine/core";
import { useDrag, type UseDragState } from "@mantine/hooks";
import { useRef, useState, type KeyboardEvent } from "react";

import { Icon } from "@/shared/components/icon";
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
  /** どれかの行をドラッグしているか */
  tipHidden: boolean;
  onToggle: () => void;
  onDrag: (state: UseDragState) => void;
  onHandleKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => void;
};

/** ドラッグ中のタブと、離したときに確定する並び */
type Drag = { tab: MovableTab; order: readonly MovableTab[] };

const labelOf = (tab: MovableTab): string => (tab === "external" ? "外部" : KIND_SPECS[tab].label);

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
const TabOrderRow = ({ tab, checked, count, dragging, tipHidden, onToggle, onDrag, onHandleKeyDown }: TabOrderRowProps) => {
  const { ref } = useDrag<HTMLButtonElement>(onDrag);
  return (
    <li data-part="kind" data-tab-row={tab} data-dragging={dragging ? true : undefined} className={classes.row}>
      {tab === "external" ? (
        <span className={classes.main}>
          <span className={classes.mark}>{checked ? <Icon name="check" /> : null}</span>
          <Icon name="link" />
          <span className={classes.label}>{labelOf(tab)}</span>
          <span className={classes.hint}>資料と一緒に表示</span>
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
      <Tooltip label={HANDLE_TIP} position="top-end" disabled={tipHidden} events={{ hover: true, focus: true, touch: false }}>
        <ActionIcon ref={ref} variant="subtle" aria-label={`${labelOf(tab)}の並び順を変更`} className={classes.handle} onKeyDown={onHandleKeyDown}>
          <Icon name="grip" />
        </ActionIcon>
      </Tooltip>
    </li>
  );
};

export const TabOrderList = ({ order, visibleKinds, counts, onToggleKind, onOrderChange }: TabOrderListProps) => {
  const list = useRef<HTMLUListElement>(null);
  const cancelDrag = useRef<(() => void) | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [status, setStatus] = useState("");
  const shown = drag?.order ?? order;

  const commit = ({ tab, next }: { tab: MovableTab; next: readonly MovableTab[] }): void => {
    if (next.join() === order.join()) return;
    onOrderChange([...next]);
    setStatus(`${labelOf(tab)}を ${String(next.length)} 件中 ${String(next.indexOf(tab) + 1)} 番目に移動しました`);
  };

  const onDrag = (tab: MovableTab, { xy, last, canceled, cancel }: UseDragState): void => {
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

  const onHandleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, tab: MovableTab): void => {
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
        {shown.map((tab) => (
          <TabOrderRow
            key={tab}
            tab={tab}
            checked={visibleKinds.includes(tab === "external" ? "docs" : tab)}
            count={counts[tab]}
            dragging={drag?.tab === tab}
            tipHidden={drag !== null}
            onToggle={() => { if (tab !== "external") onToggleKind(tab); }}
            onDrag={(state) => { onDrag(tab, state); }}
            onHandleKeyDown={(event) => { onHandleKeyDown(event, tab); }}
          />
        ))}
      </ul>
      <VisuallyHidden role="status">{status}</VisuallyHidden>
    </>
  );
};
