// 資料のカード。種類・形式・外部の資料の配信元・状態・タグを並べる

import { RecordText } from "@/shared/components/record-text";
import type { LookupRecordId } from "@/shared/core/record-ids";
import { CommentMark } from "@/shared/components/comment-mark";
import { BodyFormatBadge } from "@/shared/components/body-format-badge";
import { DiffMark, type DiffMarks } from "@/shared/components/diff-mark";
import { ExternalDocBadge } from "@/shared/components/external-doc-badge";
import { FavoriteToggle } from "@/shared/components/favorite-toggle";
import { Icon, StatusMark } from "@/shared/components/icon";
import { ItemDates } from "@/shared/components/item-dates";
import { PendingMark } from "@/shared/components/pending-mark";
import { TagList } from "@/shared/components/tag-list";
import { WithdrawnBadge } from "@/shared/components/withdrawn-badge";
import type { ScreenEdit } from "@/shared/core/edits";
import { cardSortToRowSort, INITIAL_CARD_SORT, sortItems } from "@/shared/components/card-sort";
import { favoritesFirst } from "@/shared/core/favorites";
import { docFormatOf, type ExternalDocState, type Item } from "@/shared/core/records";
import { cn } from "@/shared/lib/cn";


type DocCardProps = {
  doc: Item;
  /** タイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  inBoard: boolean;
  selected: boolean;
  marks: DiffMarks | undefined;
  comments: Record<string, number>;
  edit: ScreenEdit | null;
  onOpen: (id: string) => void;
  /** 引き渡すとタグを押せるようにし、押したタグを絞り込みに加える */
  onSelectTag?: (name: string) => void;
  /** 引き渡すとカードの右上に星を配置し、押すとお気に入りに登録・解除する */
  favorite?: { on: boolean; onToggle: () => void; disabled?: boolean };
  /** 外部の資料の取得した状態（形式の札を決める） */
  externalState?: ExternalDocState | undefined;
};

/** カードの外枠の class（ボードの中は枠・選択中の表示を `<mdmark-view>` のカードが持つ） */
const cardClassName = ({ inBoard, selected, removing, starred }: { inBoard: boolean; selected: boolean; removing: boolean; starred: boolean }): string =>
  cn("relative flex w-full flex-col gap-1 text-left", !inBoard && "rounded-card border border-border-soft bg-card p-3 hover:bg-row-hover has-focus-visible:outline-2 has-focus-visible:outline-ring", !inBoard && selected && "border-mark bg-row-selected", removing && "opacity-60", starred && (inBoard ? "pr-8" : "pr-9"));

/** カードのタイトル。ボードの中は押下を `<mdmark-view>` のカードが受けるので文字だけにし、ほかはボタンにする */
const DocCardTitle = ({ doc, lookup, inBoard, selected, onOpen }: { doc: Item; lookup: LookupRecordId; inBoard: boolean; selected: boolean; onOpen: (id: string) => void }) => {
  const descriptionId = `doc-card-ids-${doc.id}`;
  const text = <RecordText text={doc.title} mode="marker" lookup={lookup} descriptionId={descriptionId} />;
  return inBoard ? (
    <span data-id={doc.id} aria-describedby={descriptionId}>
      {text}
    </span>
  ) : (
    <button type="button" data-id={doc.id} aria-current={selected ? "true" : undefined} aria-describedby={descriptionId} className="cursor-pointer text-left outline-none after:absolute after:inset-0 after:rounded-card" onClick={() => { onOpen(doc.id); }}>
      {text}
    </button>
  );
};

export const DocCard = ({ doc, lookup, inBoard, selected, marks, comments, edit, onOpen, onSelectTag, favorite, externalState }: DocCardProps) => {
  const format = docFormatOf(doc, externalState);
  const mark = marks?.[doc.id];
  const pending = edit?.marks[doc.id];
  const count = comments[doc.id] ?? 0;
  return (
    // カードの中にタグのボタンを配置するため、外枠は div にし、タイトルのボタンの ::after をカード全体へ広げる。ボードの中は枠と押下を `<mdmark-view>` のカードが持つ
    <div data-card={doc.id} className={cardClassName({ inBoard, selected, removing: pending === "remove", starred: favorite !== undefined })}>
      {favorite === undefined ? null : (
        <span className={inBoard ? "absolute -top-0.5 -right-0.5" : "absolute top-2 right-2"}>
          <FavoriteToggle title={doc.title} on={favorite.on} onToggle={favorite.onToggle} disabled={favorite.disabled ?? false} />
        </span>
      )}
      <span className="flex items-center gap-1 text-xs text-muted-foreground">
        <Icon name={doc.doc_type === "図" ? "graph" : "cards"} className="size-3" />
        {doc.doc_type}
        {format === null ? null : <BodyFormatBadge format={format} />}
      </span>
      <h2 className="m-0 min-w-0 text-small font-medium wrap-anywhere">
        <DocCardTitle doc={doc} lookup={lookup} inBoard={inBoard} selected={selected} onOpen={onOpen} />
      </h2>
      {doc.external === undefined ? null : <ExternalDocBadge external={doc.external} />}
      {doc.withdrawn === true ? <WithdrawnBadge /> : null}
      <span className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
        {mark === undefined ? null : <DiffMark kind={mark} />}
        <span className="font-mono">{doc.id}</span>
        {inBoard || doc.status === undefined ? null : (
          <span className="inline-flex items-center gap-1">
            <StatusMark status={doc.status} />
            {doc.status}
          </span>
        )}
        {pending === undefined ? null : <PendingMark kind={pending} />}
      </span>
      <ItemDates created={doc.created} updated={doc.updated} />
      {(doc.tags ?? []).length > 0 ? (
        <span className="flex flex-wrap gap-x-1 gap-y-1.5">
          <TagList values={doc.tags} onSelect={onSelectTag} />
        </span>
      ) : null}
      {count > 0 ? (
        <span className="flex justify-end">
          <CommentMark count={count} />
        </span>
      ) : null}
    </div>
  );
};

export type DocCardsProps = {
  docs: readonly Item[];
  /** カードのタイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** 並び（`sortRows` の `sort`）。無ければ更新日時の新しい順 */
  sort?: string;
  selectedId: string | null | undefined;
  marks: DiffMarks | undefined;
  comments: Record<string, number>;
  edit: ScreenEdit | null;
  /** カードを押した。`order` は描いた並びの ID */
  onOpen: (id: string, order: string[]) => void;
  onSelectTag?: (name: string) => void;
  /** お気に入りに登録した項目の ID（引き渡すと各カードに星を配置する） */
  favorites?: ReadonlySet<string>;
  /** お気に入りを先頭に並べるか */
  favoritesFirst?: boolean;
  onToggleFavorite?: (id: string) => void;
  /** 星を押せないか（配る書き出し） */
  favoritesDisabled?: boolean;
  /** 外部の資料の取得した状態（記録の `external_docs`） */
  externalDocs?: Record<string, ExternalDocState> | undefined;
};

/** 資料のカードを並びの順に描く */
export const DocCards = ({ docs, lookup, sort = cardSortToRowSort(INITIAL_CARD_SORT.docs), selectedId, marks, comments, edit, onOpen, onSelectTag, favorites, favoritesFirst: first = false, onToggleFavorite, favoritesDisabled = false, externalDocs }: DocCardsProps) => {
  const sorted = sortItems(docs, sort);
  const ordered = first && favorites !== undefined ? favoritesFirst(sorted, favorites) : sorted;
  const order = ordered.map((doc) => doc.id);
  return ordered.map((doc) => <DocCard key={doc.id} doc={doc} lookup={lookup} inBoard={false} selected={doc.id === selectedId} marks={marks} comments={comments} edit={edit} externalState={externalDocs?.[doc.id]} onOpen={(id) => { onOpen(id, order); }} {...(onSelectTag === undefined ? {} : { onSelectTag })} {...(favorites === undefined || onToggleFavorite === undefined ? {} : { favorite: { on: favorites.has(doc.id), onToggle: () => { onToggleFavorite(doc.id); }, disabled: favoritesDisabled } })} />);
};
