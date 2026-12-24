// 項目の一覧の表（部品設計『表.tsx』）。TanStack Table と shadcn の data-table のガイドで組む。並べ替えと絞り込みの状態は使用する側が URL から引き渡す
import { ActionIcon, Button, Checkbox, Popover, Table as MantineTable } from "@mantine/core";
import { columnVisibilityFeature, tableFeatures, useTable, type ColumnDef } from "@tanstack/react-table";
import { useId, useLayoutEffect, useRef, useState, type ReactNode, type RefCallback } from "react";

import { DiffMark, type DiffMarks } from "@/shared/components/diff-mark";
import { ChoiceMark } from "@/shared/components/choice-mark";
import { CommentMark } from "@/shared/components/comment-mark";
import { FilterChips } from "@/shared/components/filter-chips";
import { Icon } from "@/shared/components/icon";
import { PendingMark } from "@/shared/components/pending-mark";
import { RecordText } from "@/shared/components/record-text";
import { TagList } from "@/shared/components/tag-list";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";
import type { PendingMarkKind } from "@/shared/core/edits";
import { toText } from "@/shared/core/format";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { TAG_FILTER_KEY, type Filters, type TagMatch } from "@/shared/core/filters";
import { filterRows, sortRows, type ListColumn } from "@/shared/core/list-rows";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { type Tag } from "@/shared/core/records";

import classes from "./table.module.css";

/** 表の行 */
export type Row = { id: string } & Record<string, unknown>;

/** 列の定義 */
export type TableColumn = {
  key: string;
  label: string;
  /** 絞り込みと並べ替えに使用する値。無ければ行の同じキーの値 */
  get?: (row: Row) => unknown;
  /** 値の並びの順 */
  order?: readonly string[];
  filterable?: boolean;
  fixed?: boolean;
  hidden?: boolean;
  num?: boolean;
  /** セルを描く。無ければ値を文字にする */
  cell?: (row: Row) => ReactNode;
};

export type TableProps = {
  kind: string;
  /** 行のタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  columns: TableColumn[];
  rows: Row[];
  /** 並べている列と向き */
  sort?: { key: string; dir: "asc" | "desc" } | null | undefined;
  filters?: Filters;
  pinTo?: string | null;
  hiddenColumns?: string[];
  marks?: DiffMarks | undefined;
  comments?: Record<string, number> | undefined;
  /** 利用者が案を選んだ検討事項の ID。含む行に案の選択のマーカーを出す */
  chosen?: ReadonlySet<string> | undefined;
  pendingMarks?: Record<string, PendingMarkKind> | undefined;
  onSort: (key: string) => void;
  onFilter: (filters: Filters) => void;
  onPin: (key: string) => void;
  onHiddenColumnsChange: (hiddenColumns: string[]) => void;
  onResetColumns: () => void;
  /** 詳細パネルで開いている項目の ID。その行を強調する */
  selectedId?: string | undefined;
  /** 行のタイトルを押した。`order` は絞り込み・並べ替えを適用した行の ID の並び */
  onOpenItem: (input: { id: string; order: string[] }) => void;
  /** 追加する項目（先頭の行に配置する） */
  addedRows?: Row[];
  onOpenAdded?: (id: string) => void;
  /** タグの組み合わせ方 */
  tagMatch?: TagMatch;
  /** 引き渡すとタグの列のタグを押せるようにし、押したタグを絞り込みに加える */
  onSelectTag?: (name: string) => void;
  /** チェックで表せないタグの式の文と、その解除 */
  tagExprText?: string | undefined;
  onClearTagExpr?: (() => void) | undefined;
  /** 引き渡すと「お気に入りのみ」のチップを出し、× で「お気に入りだけを表示する」を解除する */
  onClearFavoritesOnly?: (() => void) | undefined;
  /** 表のスクロール領域に付ける ref（スクロール位置の復元） */
  scrollRef?: RefCallback<HTMLElement> | undefined;
  /** チップの行の右端の、列の表示のボタンの左に配置する要素（画面の「項目追加」のボタン） */
  actions?: ReactNode;
};

/** 追加する項目のタイトル（まだ書き込んでいなければ「（タイトル未入力）」） */
export const addedTitle = (title: string): string => (title === "" ? "（タイトル未入力）" : title);

const features = tableFeatures({ columnVisibilityFeature });

const cellText = (value: unknown): string => {
  if (Array.isArray(value)) return value.map(String).join("・");
  return value === undefined || value === null ? "" : toText(value);
};

/** 見出しの並べ替えの向き */
const sortOf = ({ sort, key }: { sort: TableProps["sort"]; key: string }): "ascending" | "descending" | undefined => {
  if (sort?.key !== key) return undefined;
  return sort.dir === "asc" ? "ascending" : "descending";
};

/** タイトルの右に並べる行のマーカー（取り下げ・差分・案の選択・コメント・保存待ち） */
const RowMarks = ({ withdrawn, kindMark, chosen, count, pendingMark }: { withdrawn: boolean; kindMark: DiffMarks[string] | undefined; chosen: boolean; count: number; pendingMark: PendingMarkKind | undefined }) => (
  <>
    {withdrawn ? <WithdrawnBadge /> : null}
    {kindMark === undefined ? null : <DiffMark kind={kindMark} />}
    {chosen ? <ChoiceMark /> : null}
    {count > 0 ? <CommentMark count={count} /> : null}
    {pendingMark === undefined ? null : <PendingMark kind={pendingMark} />}
  </>
);

export const Table = ({ kind, lookup, columns, rows, sort, filters = {}, pinTo = null, hiddenColumns, marks, comments, chosen, pendingMarks, addedRows = [], onOpenAdded, onSort, onFilter, onPin, onHiddenColumnsChange, onResetColumns, onOpenItem, selectedId, tagMatch = "all", onSelectTag, scrollRef, tagExprText, onClearTagExpr, onClearFavoritesOnly, actions }: TableProps) => {
  const hidden = hiddenColumns ?? columns.filter((column) => column.hidden === true).map((column) => column.key);
  const defs: ColumnDef<typeof features, Row>[] = columns.map((column) => ({ id: column.key, accessorFn: (row: Row) => cellText(column.get === undefined ? row[column.key] : column.get(row)), header: column.label }));
  // 条件に合う行を、並べ替えの向きで並べる
  const listColumns: ListColumn<Row>[] = columns.map((column) => ({ key: column.key, label: column.label, get: column.get ?? ((row: Row) => row[column.key]), ...(column.order === undefined ? {} : { order: column.order }) }));
  const shownRows = sortRows({ rows: filterRows({ rows, columns: listColumns, filters, tagMatch }), columns: listColumns, sort: sort === null || sort === undefined ? undefined : `${sort.dir === "desc" ? "-" : ""}${sort.key}` });
  const table = useTable({ features, columns: defs, data: shownRows, state: { columnVisibility: Object.fromEntries(hidden.map((key) => [key, false])) }, getRowId: (row) => row.id });
  const visible = columns.filter((column) => !hidden.includes(column.key));
  const pinIndex = pinTo === null ? -1 : visible.findIndex((column) => column.key === pinTo);
  const labels = Object.fromEntries(columns.map((column) => [column.key, column.label]));
  // 固定した列の左端の位置（見出しのセルの幅を追加していく）
  const head = useRef<HTMLTableRowElement>(null);
  const columnsDropdown = useRef<HTMLDivElement>(null);
  const columnsTitleId = useId();
  const [pinLefts, setPinLefts] = useState<number[]>([]);
  // 列の数が同じまま入れ替わったときも、監視するセルを登録し直す
  const visibleKeys = visible.map((column) => column.key).join();
  useLayoutEffect(() => {
    const cells = [...(head.current?.cells ?? [])].slice(0, pinIndex + 1);
    const measure = (): void => {
      const lefts = cells.map((_, position) => cells.slice(0, position).reduce((sum, cell) => sum + cell.getBoundingClientRect().width, 0));
      setPinLefts((current) => (current.join() === lefts.join() ? current : lefts));
    };
    measure();
    // 窓やパネルの幅・書体の読み込み・行の中身で列の幅が変わるたびに合わせ直す
    const observer = new ResizeObserver(measure);
    for (const cell of cells) observer.observe(cell);
    return () => {
      observer.disconnect();
    };
  }, [pinIndex, visibleKeys]);
  // 表のブロックの見えている幅（該当なしの文言をこの幅にして、横にスクロールしても枠の左に留める）
  const wrap = useRef<HTMLDivElement>(null);
  const [wrapWidth, setWrapWidth] = useState<number | undefined>(undefined);
  useLayoutEffect(() => {
    const element = wrap.current;
    if (element === null) return;
    const observer = new ResizeObserver(() => {
      setWrapWidth(element.clientWidth);
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  /** 表のブロックの要素を記録し、スクロール位置の復元の ref にも引き渡す */
  const attachWrap = (node: HTMLDivElement | null): void => {
    wrap.current = node;
    scrollRef?.(node);
  };
  /** タグを押せるときの、タグの列のセル */
  const selectableTags = ({ column, row }: { column: TableColumn; row: Row }): ReactNode => {
    if (onSelectTag === undefined || column.key !== TAG_FILTER_KEY) return null;
    const value = column.get === undefined ? row[column.key] : column.get(row);
    const tags = Array.isArray(value) ? value.filter((entry): entry is Tag | string => typeof entry === "string" || (typeof entry === "object" && entry !== null && "name" in entry)) : [];
    return (
      <span className={classes.tags}>
        <TagList values={tags} onSelect={onSelectTag} />
      </span>
    );
  };
  /** 固定する列のセルの位置と、固定した列の境の影 */
  const pinStyle = (position: number): { "data-pinned"?: "" | "edge"; style: { left: number } | undefined } =>
    position > pinIndex ? { style: undefined } : { "data-pinned": position === pinIndex ? "edge" : "", style: { left: pinLefts[position] ?? 0 } };
  return (
    <div data-kind={kind} className={classes.root}>
      <div className={classes.toolbar}>
        <FilterChips filters={filters} labels={labels} tagMatch={tagMatch} onFilter={onFilter} {...(tagExprText === undefined || onClearTagExpr === undefined ? {} : { tagExprText, onClearTagExpr })} {...(onClearFavoritesOnly === undefined ? {} : { onClearFavoritesOnly })} />
        <div className={classes.actions}>
          {actions}
          <Popover
            onOpen={() => {
              // 開いたら最初の押せるチェックボックスへフォーカスを移す（フォーカスは閉じ込めない）
              requestAnimationFrame(() => columnsDropdown.current?.querySelector<HTMLInputElement>("input:not(:disabled)")?.focus());
            }}
          >
            <Popover.Target>
              <ActionIcon variant="default" aria-label="列の表示" data-tooltip="列の表示">
                <Icon name="cols" />
              </ActionIcon>
            </Popover.Target>
            <Popover.Dropdown ref={columnsDropdown} aria-labelledby={columnsTitleId}>
              <h2 id={columnsTitleId} className={classes.columnsTitle}>列の表示</h2>
              {columns.map((column) => (
                <label key={column.key} className={classes.columnOption}>
                  <Checkbox
                    checked={!hidden.includes(column.key)}
                    disabled={column.fixed === true}
                    onChange={(event) => {
                      onHiddenColumnsChange(event.target.checked ? hidden.filter((key) => key !== column.key) : [...hidden, column.key]);
                    }}
                  />
                  {column.label}
                </label>
              ))}
              <Button variant="subtle" onClick={onResetColumns}>
                列・並べ替え・固定を初期設定に戻す
              </Button>
            </Popover.Dropdown>
          </Popover>
        </div>
      </div>
      <div ref={attachWrap} className={classes.scroll}>
        <MantineTable className={classes.table}>
          <MantineTable.Thead className={classes.head}>
            <tr ref={head}>
              {visible.map((column, position) => {
                const direction = sortOf({ sort, key: column.key });
                const pin = pinStyle(position);
                return (
                  <MantineTable.Th key={column.key} aria-sort={direction ?? "none"} {...pin} data-num={column.num === true || undefined} className={classes.headCell}>
                    <span className={classes.headInner}>
                      <button type="button" data-sort={column.key} aria-label={`${column.label}で並べ替え`} className={classes.sortButton} onClick={() => { onSort(column.key); }}>
                        {column.label}
                        <Icon name="updown" className={classes.sortIcon} />
                      </button>
                      <button type="button" data-pin={column.key} aria-pressed={pinTo === column.key} aria-label={`${column.label}まで固定`} data-tooltip={`${column.label}まで固定`} className={classes.pinButton} onClick={() => { onPin(column.key); }}>
                        <Icon name={pinTo === column.key ? "pin" : "pin-off"} className={classes.pinIcon} />
                      </button>
                    </span>
                  </MantineTable.Th>
                );
              })}
            </tr>
          </MantineTable.Thead>
          <MantineTable.Tbody>
            {addedRows.map((row) => (
              <MantineTable.Tr key={row.id} data-new-id={row.id} className={classes.addedRow}>
                {visible.map((column) => (
                  <MantineTable.Td key={column.key} className={classes.cell}>
                    {column.key === "id" ? (
                      <span className={classes.none}>—</span>
                    ) : column.key === "title" ? (
                      <span className={classes.titleCell}>
                        <button type="button" className={classes.titleButton} onClick={() => { onOpenAdded?.(row.id); }}>
                          {addedTitle(cellText(row["title"]))}
                        </button>
                        <PendingMark kind={pendingMarks?.[row.id] ?? "pending"} />
                      </span>
                    ) : (
                      (column.cell?.(row) ?? cellText(column.get === undefined ? row[column.key] : column.get(row)))
                    )}
                  </MantineTable.Td>
                ))}
              </MantineTable.Tr>
            ))}
            {table.getRowModel().rows.length === 0 && addedRows.length === 0 ? (
              <tr>
                <td colSpan={visible.length} className={classes.emptyCell}>
                  <p data-no-match className={classes.empty} style={{ width: wrapWidth }}>{`該当する${KIND_SPECS[kind as Kind].label}はありません。別の条件を試してください。`}</p>
                </td>
              </tr>
            ) : null}
            {table.getRowModel().rows.map(({ original: row }) => (
              <MantineTable.Tr key={row.id} data-id={row.id} data-withdrawn={row["withdrawn"] === true || undefined} data-selected={row.id === selectedId || undefined} className={classes.row}>
                {visible.map((column, position) => {
                  const content = selectableTags({ column, row }) ?? column.cell?.(row) ?? cellText(column.get === undefined ? row[column.key] : column.get(row));
                  return (
                    <MantineTable.Td key={column.key} {...pinStyle(position)} data-nowrap={column.key !== "title" || undefined} data-num={column.num === true || undefined} className={classes.cell}>
                      {column.key === "title" ? (
                        <span className={classes.titleCell}>
                          <button type="button" data-id={row.id} aria-current={row.id === selectedId ? "true" : undefined} aria-describedby={`table-ids-${row.id}`} className={classes.titleButton} onClick={() => { onOpenItem({ id: row.id, order: shownRows.map((shownRow) => shownRow.id) }); }}>
                            {column.cell === undefined ? <RecordText text={cellText(row["title"])} mode="marker" lookup={lookup} descriptionId={`table-ids-${row.id}`} /> : content}
                          </button>
                          <RowMarks withdrawn={row["withdrawn"] === true} kindMark={marks?.[row.id]} chosen={chosen?.has(row.id) === true} count={comments?.[row.id] ?? 0} pendingMark={pendingMarks?.[row.id]} />
                        </span>
                      ) : (
                        content
                      )}
                    </MantineTable.Td>
                  );
                })}
              </MantineTable.Tr>
            ))}
          </MantineTable.Tbody>
        </MantineTable>
      </div>
    </div>
  );
};
