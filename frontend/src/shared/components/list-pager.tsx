// 一覧のページの切り替え。全体の件数と今の範囲、ページの番号、変更のある項目を含むページのマーカーを出す
import { Pagination, useMatches, VisuallyHidden } from "@mantine/core";
import { usePagination } from "@mantine/hooks";

import { PAGE_SIZE, pageCountOf } from "@/shared/core/paging";

import classes from "./list-pager.module.css";

type ListPagerProps = {
  /** 切り替える一覧の名前（読み上げに使用する。「資料」「完了の列」など） */
  label: string;
  /** 全てのページの項目の件数 */
  total: number;
  page: number;
  onChange: (page: number) => void;
  /** 差分の表示の間、変更のある項目を含むページ */
  changedPages?: ReadonlySet<number>;
  /** ボードの列に配置する小さい表示。件数は列の見出しが持つため出さない */
  compact?: boolean;
  /** 画面の幅によらず幅の狭い領域（左のパネル）に配置する。今のページの隣の番号を省く */
  narrow?: boolean;
};

const NO_PAGES: ReadonlySet<number> = new Set();

const countText = (count: number): string => count.toLocaleString("ja-JP");

/** 番号を省いた範囲（`…`）の、始めと終わりのページ */
const omittedOf = ({ range, at }: { range: readonly (number | "dots")[]; at: number }): { first: number; last: number } => ({ first: Number(range[at - 1]) + 1, last: Number(range[at + 1]) - 1 });

const hasBetween = ({ pages, first, last }: { pages: ReadonlySet<number>; first: number; last: number }): boolean => [...pages].some((page) => page >= first && page <= last);

/** 変更のある項目を含むページのマーカー */
const ChangedDot = () => <span aria-hidden="true" className={classes.dot} />;

export const ListPager = ({ label, total, page, onChange, changedPages = NO_PAGES, compact = false, narrow = false }: ListPagerProps) => {
  const pages = pageCountOf(total);
  // 狭い幅では、桁の多い番号でも 1 行に収まるように、今のページの隣の番号を省く
  const siblings = useMatches({ base: 0, sm: compact || narrow ? 0 : 1 });
  const { range } = usePagination({ total: pages, page, siblings, boundaries: 1 });
  if (pages === 1) return null;
  const first = (page - 1) * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE);
  const rangeText = `${countText(total)} 件中 ${countText(first)}〜${countText(last)} 件`;
  return (
    <nav aria-label={`${label}のページ`} data-list-pager data-compact={compact || undefined} data-narrow={narrow || undefined} className={classes.pager}>
      {compact ? <VisuallyHidden role="status">{rangeText}</VisuallyHidden> : <p role="status" className={classes.range}>{rangeText}</p>}
      <Pagination.Root total={pages} value={page} siblings={siblings} boundaries={1} onChange={onChange} classNames={{ control: classes.control, dots: classes.dots }}>
        <div className={classes.controls}>
          {/* 端のページでもフォーカスを失わないよう、無効のボタンにせず `aria-disabled` で示す */}
          <Pagination.Previous disabled={false} aria-disabled={page === 1} aria-label="前のページ" data-tooltip="前のページ" onClick={() => { if (page > 1) onChange(page - 1); }} />
          {range.map((entry, at) => {
            if (entry === "dots") {
              const omitted = omittedOf({ range, at });
              const changed = hasBetween({ pages: changedPages, ...omitted });
              return (
                <span key={`dots-${String(omitted.first)}`} className={classes.omitted} {...(changed ? { role: "img", "aria-label": `${String(omitted.first)}〜${String(omitted.last)} ページに変更あり`, "data-tooltip": `${String(omitted.first)}〜${String(omitted.last)} ページに変更あり` } : {})}>
                  <Pagination.Dots />
                  {changed ? <ChangedDot /> : null}
                </span>
              );
            }
            const changed = changedPages.has(entry);
            return (
              <Pagination.Control key={entry} active={entry === page} aria-current={entry === page ? "page" : undefined} aria-label={`${String(entry)} ページ${changed ? "（変更あり）" : ""}`} {...(changed ? { "data-tooltip": "変更あり" } : {})} onClick={() => { if (entry !== page) onChange(entry); }}>
                {entry}
                {changed ? <ChangedDot /> : null}
              </Pagination.Control>
            );
          })}
          <Pagination.Next disabled={false} aria-disabled={page === pages} aria-label="次のページ" data-tooltip="次のページ" onClick={() => { if (page < pages) onChange(page + 1); }} />
        </div>
      </Pagination.Root>
    </nav>
  );
};
