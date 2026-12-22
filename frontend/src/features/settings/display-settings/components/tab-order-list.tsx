// 表示する種類と、タブの並び順の一覧。行の右端のつまみをドラッグするか、つまみで ↑・↓・Home・End を押して並べ替える
import { ActionIcon, Checkbox, Tooltip, VisuallyHidden } from "@mantine/core";
import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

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

export const TabOrderList = ({ order, visibleKinds, counts, onToggleKind, onOrderChange }: TabOrderListProps) => {
  const list = useRef<HTMLUListElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [status, setStatus] = useState("");
  const shown = drag?.order ?? order;

  const commit = ({ tab, next }: { tab: MovableTab; next: readonly MovableTab[] }): void => {
    if (next.join() === order.join()) return;
    onOrderChange([...next]);
    setStatus(`${labelOf(tab)}を ${String(next.length)} 件中 ${String(next.indexOf(tab) + 1)} 番目に移動しました`);
  };

  const startDrag = (event: PointerEvent<HTMLButtonElement>, tab: MovableTab): void => {
    if (event.button !== 0) return;
    // 並べ替えで行の要素が動いても受け続けるよう、動かない一覧がポインターを受ける
    list.current?.setPointerCapture(event.pointerId);
    setDrag({ tab, order });
  };

  const onPointerMove = (event: PointerEvent<HTMLUListElement>): void => {
    if (drag === null) return;
    const to = rowIndexAt({ list: event.currentTarget, clientY: event.clientY });
    if (to !== drag.order.indexOf(drag.tab)) setDrag({ tab: drag.tab, order: moveTab({ order: drag.order, tab: drag.tab, to }) });
  };

  const onPointerUp = (): void => {
    if (drag === null) return;
    commit({ tab: drag.tab, next: drag.order });
    setDrag(null);
  };

  const onHandleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, tab: MovableTab): void => {
    // ドラッグ中の Esc は、パネルを閉じずに並べ替えを取り消す
    if (event.key === "Escape" && drag !== null) {
      event.stopPropagation();
      setDrag(null);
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
      <ul ref={list} className={classes.list} data-part="tab-order" data-dragging={drag === null ? undefined : true} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={() => { setDrag(null); }}>
        {shown.map((tab) => (
          <li key={tab} data-part="kind" data-tab-row={tab} data-dragging={drag?.tab === tab ? true : undefined} className={classes.row}>
            {tab === "external" ? (
              <span className={classes.main}>
                <span className={classes.mark}>{visibleKinds.includes("docs") ? <Icon name="check" /> : null}</span>
                <Icon name="link" />
                <span className={classes.label}>{labelOf(tab)}</span>
                <span className={classes.hint}>資料と一緒に表示</span>
                <span className={classes.count}>{counts[tab] ?? ""}</span>
              </span>
            ) : (
              <label className={classes.main}>
                <Checkbox value={tab} checked={visibleKinds.includes(tab)} onChange={() => { onToggleKind(tab); }} />
                <Icon name={KIND_SPECS[tab].view.icon} />
                <span data-part="label" className={classes.label}>{labelOf(tab)}</span>
                <span data-part="count" className={classes.count}>{counts[tab] ?? ""}</span>
              </label>
            )}
            <Tooltip label={HANDLE_TIP} position="top-end" disabled={drag !== null} events={{ hover: true, focus: true, touch: false }}>
              <ActionIcon variant="subtle" aria-label={`${labelOf(tab)}の並び順を変更`} className={classes.handle} onPointerDown={(event) => { startDrag(event, tab); }} onKeyDown={(event) => { onHandleKeyDown(event, tab); }}>
                <Icon name="grip" />
              </ActionIcon>
            </Tooltip>
          </li>
        ))}
      </ul>
      <VisuallyHidden role="status">{status}</VisuallyHidden>
    </>
  );
};
