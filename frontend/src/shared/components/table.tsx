// 項目の一覧の表（部品設計『表.tsx』）。TanStack Table と shadcn の data-table のガイドで組む。並べ替えと絞り込みの状態は使用する側が URL から引き渡す
import { toText } from "@/shared/core/format";
import { columnVisibilityFeature, tableFeatures, useTable, type ColumnDef } from "@tanstack/react-table";
import { useLayoutEffect, useRef, useState, type ReactNode, type RefCallback } from "react";

import { DiffMark, type DiffMarks } from "@/shared/components/diff-mark";
import { ChoiceMark } from "@/shared/components/choice-mark";
import { CommentMark } from "@/shared/components/comment-mark";
import { FilterChips } from "@/shared/components/filter-chips";
import { Icon } from "@/shared/components/icon";
import { PendingMark } from "@/shared/components/pending-mark";
import { RecordText } from "@/shared/components/record-text";
import { TagList } from "@/shared/components/tag-list";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";
import { Button } from "@/shared/components/ui/button";
import { Checkbox } from "@/shared/components/ui/checkbox";
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from "@/shared/components/ui/popover";
import { TableBody, TableCell, TableHead, TableHeader, TableRoot, TableRow } from "@/shared/components/ui/table";
import type { PendingMarkKind } from "@/shared/core/edits";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { TAG_FILTER_KEY, type Filters, type TagMatch } from "@/shared/core/filters";
import { filterRows, sortRows, type ListColumn } from "@/shared/core/list-rows";
import { KIND_SPECS, type Kind } from "@/shared/core/kinds";
import { type Tag } from "@/shared/core/records";
import { cn } from "@/shared/lib/cn";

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
  onOpenItem: (id: string, order: string[]) => void;
  /** 追加する項目（先頭の行に配置する） */
  addedRows?: Row[];
  onOpenAdded?: (id: string) => void;
  /** タグの組み合わせ方 */
  tagMatch?: TagMatch;
  /** 引き渡すとタグの列のタグを押せるようにし、押したタグを絞り込みに加える */
  onSelectTag?: (name: string) => void;
  /** チェックで表せないタグの式の文と、その解除 */
  tagExprText?: string;
  onClearTagExpr?: () => void;
  /** 引き渡すと「お気に入りのみ」のチップを出し、× で「お気に入りだけを表示する」を解除する */
  onClearFavoritesOnly?: () => void;
  /** 表のスクロール領域に付ける ref（スクロール位置の復元） */
  scrollRef?: RefCallback<HTMLElement>;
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
const sortOf = (sort: TableProps["sort"], key: string): "ascending" | "descending" | undefined => {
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
  const [pinLefts, setPinLefts] = useState<number[]>([]);
  useLayoutEffect(() => {
    const cells = [...(head.current?.cells ?? [])].slice(0, pinIndex + 1);
    const lefts = cells.map((_, position) => cells.slice(0, position).reduce((sum, cell) => sum + cell.getBoundingClientRect().width, 0));
    setPinLefts((current) => (current.join() === lefts.join() ? current : lefts));
  }, [pinIndex, visible.length, shownRows.length]);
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
  const selectableTags = (column: TableColumn, row: Row): ReactNode => {
    if (onSelectTag === undefined || column.key !== TAG_FILTER_KEY) return null;
    const value = column.get === undefined ? row[column.key] : column.get(row);
    const tags = Array.isArray(value) ? value.filter((entry): entry is Tag | string => typeof entry === "string" || (typeof entry === "object" && entry !== null && "name" in entry)) : [];
    return (
      <span className="inline-flex flex-wrap gap-x-1 gap-y-1.5">
        <TagList values={tags} onSelect={onSelectTag} />
      </span>
    );
  };
  /** 固定する列のセルの位置と、固定した列の境の影 */
  const pinStyle = (position: number): { className: string | false; style: { left: number } | undefined } =>
    position > pinIndex ? { className: false, style: undefined } : { className: cn("sticky", position === pinIndex && "shadow-pin-edge"), style: { left: pinLefts[position] ?? 0 } };
  return (
    <div data-kind={kind} className="flex min-h-0 flex-col gap-3">
      <div className="flex items-start gap-2">
        <FilterChips filters={filters} labels={labels} tagMatch={tagMatch} onFilter={onFilter} {...(tagExprText === undefined || onClearTagExpr === undefined ? {} : { tagExprText, onClearTagExpr })} {...(onClearFavoritesOnly === undefined ? {} : { onClearFavoritesOnly })} />
        <div className="ml-auto flex flex-none items-center gap-1">
          {actions}
          <Popover>
            <PopoverTrigger render={<Button variant="outline" size="icon" aria-label="列の表示" title="列の表示" />}>
              <Icon name="cols" />
            </PopoverTrigger>
            <PopoverContent>
              <PopoverTitle className="mb-1 text-small font-medium">列の表示</PopoverTitle>
              {columns.map((column) => (
                <label key={column.key} className="flex items-center gap-1 py-0.5 text-small">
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
              <Button variant="ghost" onClick={onResetColumns}>
                列・並べ替え・固定を初期設定に戻す
              </Button>
            </PopoverContent>
          </Popover>
        </div>
      </div>
      <div ref={attachWrap} className="min-h-0 overflow-auto rounded-control border border-border-soft">
        <TableRoot>
          <TableHeader>
            <tr ref={head}>
              {visible.map((column, position) => {
                const direction = sortOf(sort, column.key);
                const pin = pinStyle(position);
                return (
                  <TableHead key={column.key} aria-sort={direction ?? "none"} style={pin.style} className={cn("group/head", pin.className, pin.className !== false && "z-20 bg-thead", column.num === true && "text-right")}>
                    <span className="inline-flex items-center gap-1">
                      <button type="button" data-sort={column.key} aria-label={`${column.label}で並べ替え`} className="inline-flex min-h-6 min-w-6 cursor-pointer items-center gap-0.5" onClick={() => { onSort(column.key); }}>
                        {column.label}
                        <Icon name="updown" className={cn("size-3", direction === undefined && "text-subtle-foreground opacity-0 group-focus-within/head:opacity-100 group-hover/head:opacity-100")} />
                      </button>
                      <button type="button" data-pin={column.key} aria-pressed={pinTo === column.key} aria-label={`${column.label}まで固定`} className="inline-flex size-6 cursor-pointer items-center justify-center text-subtle-foreground hover:text-foreground" onClick={() => { onPin(column.key); }}>
                        <Icon name={pinTo === column.key ? "pin" : "pin-off"} className="size-3" />
                      </button>
                    </span>
                  </TableHead>
                );
              })}
            </tr>
          </TableHeader>
          <TableBody>
            {addedRows.map((row) => (
              <TableRow key={row.id} data-new-id={row.id} className="border-dashed">
                {visible.map((column) => (
                  <TableCell key={column.key}>
                    {column.key === "id" ? (
                      <span className="text-muted-foreground">—</span>
                    ) : column.key === "title" ? (
                      <span className="inline-flex flex-wrap items-center gap-1">
                        <button type="button" className="cursor-pointer text-left underline-offset-2 hover:underline" onClick={() => { onOpenAdded?.(row.id); }}>
                          {addedTitle(cellText(row["title"]))}
                        </button>
                        <PendingMark kind={pendingMarks?.[row.id] ?? "pending"} />
                      </span>
                    ) : (
                      (column.cell?.(row) ?? cellText(column.get === undefined ? row[column.key] : column.get(row)))
                    )}
                  </TableCell>
                ))}
              </TableRow>
            ))}
            {table.getRowModel().rows.length === 0 && addedRows.length === 0 ? (
              <tr>
                <td colSpan={visible.length} className="p-0 text-muted-foreground">
                  <p data-no-match className="sticky left-0 p-4" style={{ width: wrapWidth }}>{`該当する${KIND_SPECS[kind as Kind].label}はありません。別の条件を試してください。`}</p>
                </td>
              </tr>
            ) : null}
            {table.getRowModel().rows.map(({ original: row }) => (
              <TableRow key={row.id} data-id={row.id} className={cn(row["withdrawn"] === true && "text-muted-foreground", row.id === selectedId && "bg-row-selected")}>
                {visible.map((column, position) => {
                  const content = selectableTags(column, row) ?? column.cell?.(row) ?? cellText(column.get === undefined ? row[column.key] : column.get(row));
                  return (
                    <TableCell key={column.key} style={pinStyle(position).style} className={cn(pinStyle(position).className, pinStyle(position).className !== false && (row.id === selectedId ? "bg-row-selected" : "bg-card"), column.key !== "title" && "whitespace-nowrap", column.num === true && "text-right")}>
                      {column.key === "title" ? (
                        <span className="inline-flex flex-wrap items-center gap-1">
                          <button type="button" data-id={row.id} aria-current={row.id === selectedId ? "true" : undefined} aria-describedby={`table-ids-${row.id}`} className="cursor-pointer text-left underline-offset-2 hover:underline" onClick={() => { onOpenItem(row.id, shownRows.map((shownRow) => shownRow.id)); }}>
                            {column.cell === undefined ? <RecordText text={cellText(row["title"])} mode="marker" lookup={lookup} descriptionId={`table-ids-${row.id}`} /> : content}
                          </button>
                          <RowMarks withdrawn={row["withdrawn"] === true} kindMark={marks?.[row.id]} chosen={chosen?.has(row.id) === true} count={comments?.[row.id] ?? 0} pendingMark={pendingMarks?.[row.id]} />
                        </span>
                      ) : (
                        content
                      )}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </TableRoot>
      </div>
    </div>
  );
};
