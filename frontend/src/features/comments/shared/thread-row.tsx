// スレッドの行（部品設計『スレッドの行.tsx』）。状態の札・タイトル・向けた項目・最後の作成者と日時・レビュー中のマーカー・タグを出し、押すとそのスレッドを開く
import { AUTHOR_LABELS, KeepMark, PendingMark, STATE_LABELS, ThreadState, UnseenMark, type ThreadStateKind } from "@/features/comments/shared/thread-state";
import { Icon } from "@/shared/components/icon";
import { RecordText } from "@/shared/components/record-text";
import { hasUnseen, threadTitle, type ReviewItem, type Thread } from "@/shared/core/comments";
import { targetLabel } from "@/shared/core/edits";
import { formatJst } from "@/shared/core/format";
import type { LookupRecordId } from "@/shared/core/record-ids";

import classes from "./thread-row.module.css";

type ThreadRowProps = {
  /** 送信したスレッド。`pending` とどちらか片方 */
  thread?: Thread | null;
  /** まだ送信していない新規スレッドの最初の書き込み */
  pending?: ReviewItem | null;
  hasPendingReply?: boolean;
  activeTag?: string | null;
  /** タイトルの中の ID から記録の項目・スレッドを検索する */
  lookup: LookupRecordId;
  /** 向け先の名前。省くと、一覧を参照しない名前にする */
  nameOf?: (target: string) => string;
  /** 向け先の CLAUDE.md の直上のフォルダの名前 */
  folderOf?: (target: string) => string | null;
  onOpen: (id: string) => void;
  onTag: (tag: string) => void;
};

// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const ThreadRow = ({ thread = null, pending = null, hasPendingReply = false, activeTag = null, lookup, nameOf = targetLabel, folderOf = () => null, onOpen, onTag }: ThreadRowProps) => {
  const last = thread?.posts.at(-1) ?? null;
  const sent = thread !== null && last !== null;
  const id = sent ? thread.id : (pending?.id ?? "");
  const target = sent ? thread.target : (pending?.target ?? null);
  const folder = target === null ? null : folderOf(target);
  const targetText = target === null ? null : [nameOf(target), folder].filter((part) => part !== null).join(" ");
  const author = sent ? last.author : "user";
  const created = sent ? last.created : (pending?.created ?? "");
  const title = sent ? threadTitle(thread) : ((pending?.body ?? "").split("\n")[0] ?? "");
  // 行を開くボタンの aria-describedby が指す、タイトルの中の ID の説明
  const titleIdsId = `thread-row-ids-${id}`;
  const summarized = sent && thread.summary !== null && thread.summary !== "";
  const kept = sent && thread.keep !== null;
  const status: ThreadStateKind = sent ? thread.status : "pending";
  const unseen = sent && hasUnseen(thread);
  // 未読の行は、読み上げの名前が状態の次に「未読」を読み込む
  const openLabel = unseen ? [STATE_LABELS[status].label, "未読", title, targetText, AUTHOR_LABELS[author], formatJst(created), kept ? "保持中" : null, hasPendingReply ? "レビュー中の返信あり" : null].filter((part) => part !== null).join("、") : undefined;
  return (
    <li data-thread={sent ? id : undefined} data-pending={sent ? undefined : id} data-unread={unseen ? "" : undefined} className={classes.row}>
      <button type="button" aria-label={openLabel} aria-describedby={titleIdsId} data-with-tags={(sent && thread.tags.length > 0) || undefined} className={classes.open} data-focus={sent ? `thread:${id}` : `thread:new:${id}`} onClick={() => { onOpen(id); }}>
        <span data-part="line1" className={classes.line1}>
          <ThreadState status={status} />
          <span data-part="title" data-summarized={summarized || undefined} className={classes.title}>
            <RecordText text={title} mode="marker" lookup={lookup} descriptionId={titleIdsId} tooltip={false} />
          </span>
        </span>
        <span data-part="line2" className={classes.line2}>
          {unseen ? <UnseenMark /> : null}
          {target === null ? null : <span data-part="target" title={targetText ?? undefined} className={classes.target}>{targetText}</span>}
          <span data-part="author" className={classes.author}>{AUTHOR_LABELS[author]}</span>
          <time dateTime={created} className={classes.created}>
            {created === "" ? "" : formatJst(created)}
          </time>
          {kept ? <KeepMark /> : null}
          {hasPendingReply ? <PendingMark /> : null}
        </span>
      </button>
      {!sent || thread.tags.length === 0 ? null : (
        <span data-part="tags" className={classes.tags}>
          {thread.tags.map((tag) => (
            <button key={tag} type="button" aria-pressed={tag === activeTag} aria-label={`タグ「${tag}」で絞る`} data-focus={`tag:${id}:${tag}`} className={classes.tag} onClick={() => { onTag(tag); }}>
              <Icon name="hash" className={classes.icon} />
              {tag}
            </button>
          ))}
        </span>
      )}
    </li>
  );
};
