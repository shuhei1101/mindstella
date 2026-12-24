// 一覧の表の共通の列
import { FavoriteToggle } from "@/shared/components/favorite-toggle";
import { StatusMark } from "@/shared/components/icon";
import type { Row, TableColumn } from "@/shared/components/table";
import { TagList } from "@/shared/components/tag-list";
import { FAVORITE_COLUMN_KEY, FAVORITE_ORDER } from "@/shared/core/favorites";
import { formatItemDateTime } from "@/shared/core/format";
import { tagNames, type Tag } from "@/shared/core/records";

import classes from "./list-columns.module.css";

const textOf = ({ row, key }: { row: Row; key: string }): string | undefined => {
  const value = row[key];
  return typeof value === "string" ? value : undefined;
};

/** 行の値を文字の配列で取る */
export const rowTexts = ({ row, key }: { row: Row; key: string }): string[] => {
  const value = row[key];
  return Array.isArray(value) ? value.map(String) : [];
};

const rowTags = (row: Row): string[] => tagNames(row["tags"] as readonly (Tag | string)[] | undefined);

/** 日時の列。セルは表示の書式の `time`、並べ替えと絞り込みは元の ISO 8601 の値で行う */
const dateColumn = ({ key, label }: { key: "created" | "updated"; label: string }) =>
  ({
    key,
    label,
    get: (row: Row) => textOf({ row, key }),
    cell: (row: Row) => {
      const value = textOf({ row, key });
      return value === undefined || formatItemDateTime({ iso: value }) === "" ? null : (
        <time dateTime={value} className={classes.time}>
          {formatItemDateTime({ iso: value })}
        </time>
      );
    },
  }) satisfies TableColumn;

/** ID の並びを押せるタイトルに並べる */
export const IdLinks = ({ ids, titleOf, onOpen }: { ids: readonly string[]; titleOf: (id: string) => string; onOpen: (id: string) => void }) => (
  <span className={classes.idLinks}>
    {ids.map((id) => (
      <button key={id} type="button" data-id={id} title={titleOf(id)} className={classes.idLink} onClick={() => { onOpen(id); }}>
        {id}
      </button>
    ))}
  </span>
);

export const commonColumns = () => ({
  id: { key: "id", label: "ID", get: (row: Row) => row.id, cell: (row: Row) => <span className={classes.id}>{row.id}</span> } satisfies TableColumn,
  title: (label = "タイトル"): TableColumn => ({ key: "title", label, fixed: true, get: (row) => textOf({ row, key: "title" }) }),
  status: (order: readonly string[]): TableColumn => ({
    key: "status",
    label: "状態",
    filterable: true,
    order,
    get: (row) => textOf({ row, key: "status" }),
    cell: (row) => {
      const status = textOf({ row, key: "status" });
      return status === undefined ? null : (
        <span className={classes.status}>
          <StatusMark status={status} />
          {status}
        </span>
      );
    },
  }),
  tags: { key: "tags", label: "タグ", filterable: true, get: rowTags, cell: (row: Row) => <TagList values={rowTags(row)} /> } satisfies TableColumn,
  text: ({ key, label, ...options }: { key: string; label: string } & Partial<TableColumn>): TableColumn => ({ key, label, get: (row) => textOf({ row, key }), ...options }),
  created: dateColumn({ key: "created", label: "作成日時" }),
  updated: dateColumn({ key: "updated", label: "更新日時" }),
});

/** 表の一番左に配置する星の列。隠せず、見出しで並べ替える（昇順でお気に入りが先頭） */
export const favoriteColumn = ({ favorites, onToggle, disabled = false }: { favorites: ReadonlySet<string>; onToggle: (id: string) => void; disabled?: boolean }): TableColumn => ({
  key: FAVORITE_COLUMN_KEY,
  label: "お気に入り",
  fixed: true,
  order: FAVORITE_ORDER,
  get: (row) => (favorites.has(row.id) ? FAVORITE_ORDER[0] : FAVORITE_ORDER[1]),
  cell: (row) => <FavoriteToggle title={textOf({ row, key: "title" }) ?? row.id} on={favorites.has(row.id)} onToggle={() => { onToggle(row.id); }} disabled={disabled} />,
});
