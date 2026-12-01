// 未読の AI の書き込み・未決定・要見直し・確認中の資料に共通の、件数と行と「すべて表示」のタイル
import { Icon, type IconName, StatusMark } from "@/shared/components/icon";
import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";

/** タイルに出す件数 */
const LIST_LIMIT = 3;

/** タイルの 1 行（項目かスレッド） */
export type ListTileRow = {
  id: string;
  /** 行の文字の前に添える ID（スレッドの行だけ） */
  prefix?: string | undefined;
  /** 行の文字（項目はタイトル、スレッドは要約） */
  label: string;
  /** 状態のマーカーに出す状態。スレッドの行は持たない */
  status?: string | undefined;
  /** 行の右に添える文字（スレッドの最後の未読の書き込みの日時） */
  note?: string | undefined;
};

export type ListTileProps = {
  /** タイルの項目 ID（画面設計） */
  tileId: string;
  /** 見出しの要素の id */
  headingId: string;
  icon: IconName;
  title: string;
  rows: ListTileRow[];
  /** 行の文字の中の ID から記録の項目・スレッドを検索する関数（部品『記録の文字』の `lookup`） */
  lookup: LookupRecordId;
  /** 0 件のときに出す文 */
  emptyText: string;
  /** 「すべて表示」を押したとき。引き渡さないと出さない（その種類の画面を表示しないとき） */
  onShowAll?: (() => void) | undefined;
  onOpen: (id: string) => void;
};

export const ListTile = ({ tileId, headingId, icon, title, rows, lookup, emptyText, onShowAll, onOpen }: ListTileProps) => (
  <section id={tileId} aria-labelledby={headingId} className="min-w-0 rounded-control bg-card px-6.5 py-6 @max-3xl:p-5 dark:border dark:border-border-soft">
    <TileHead id={headingId} icon={icon} title={title} count={rows.length > 0 ? rows.length : null} onShowAll={onShowAll} />
    <p className="mt-1.5 mb-2.5 mono text-num/tight font-bold tracking-tight">{rows.length}</p>
    {rows.length === 0 ? (
      <p className="my-1.5 text-subtle-foreground">{emptyText}</p>
    ) : (
      <ul className="m-0 grid list-none gap-1.5 p-0">
        {rows.slice(0, LIST_LIMIT).map((row) => (
          <li key={row.id} className="grid gap-0.5">
            <button
              type="button"
              data-id={row.id}
              aria-describedby={`${tileId}-ids-${row.id}`}
              onClick={() => {
                onOpen(row.id);
              }}
              className="group flex cursor-pointer items-center gap-2 border-0 bg-transparent p-0 text-left font-semibold hover:text-mark"
            >
              {row.status === undefined ? null : <StatusMark status={row.status} />}
              <span>
                {row.prefix === undefined ? null : `${row.prefix} `}
                <RecordText text={row.label} mode="marker" lookup={lookup} descriptionId={`${tileId}-ids-${row.id}`} />
              </span>
              <span aria-hidden="true" className="text-subtle-foreground">
                <Icon name="chev" />
              </span>
            </button>
            {row.note === undefined ? null : <span className="text-xs text-subtle-foreground">{row.note}</span>}
          </li>
        ))}
      </ul>
    )}
  </section>
);

/** タイルの見出し（アイコンと名前）と、右端の「すべて表示（N 件）」 */
export const TileHead = ({
  id,
  icon,
  title,
  count,
  onShowAll,
}: {
  id: string;
  icon: IconName;
  title: string;
  /** 「すべて表示」に添える件数。null なら「すべて表示」を出さない */
  count: number | null;
  onShowAll?: (() => void) | undefined;
}) => (
  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
    <h2 id={id} className="m-0 flex items-center gap-2 text-h2 font-semibold whitespace-nowrap text-muted-foreground">
      <Icon name={icon} />
      {/* eslint-disable-next-line no-restricted-syntax -- タイルの見出しの固定の文言で、記録の文字ではない */}
      {title}
    </h2>
    {count === null || onShowAll === undefined ? null : (
      <button
        type="button"
        onClick={onShowAll}
        className="cursor-pointer border-0 bg-transparent p-0 text-small font-semibold whitespace-nowrap text-mark hover:underline hover:underline-offset-3"
      >
        すべて表示（{count} 件）
      </button>
    )}
  </div>
);
