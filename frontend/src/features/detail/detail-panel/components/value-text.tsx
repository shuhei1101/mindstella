// Markdown で描く値。描いた後に本文と同じく、本文のマーカー・項目の ID・スレッドの ID のリンクを付ける
import { createContext, useContext, useEffect, useRef } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { blockMedia, linkBody, renderMarkdown, withHardBreaks } from "@/shared/core/body-links";
import { decorateMarkdown } from "@/shared/core/markdown-decorate";
import type { RecordIndex } from "@/shared/core/records";
import type { LookupThread, OpenThread } from "@/shared/core/thread-ids";
import { blockVoicePlayback, useVoiceMediaBlocked } from "@/shared/stores/voice-store";

/** 値の欄のリンクに使用する、本文を描く要素と同じ値 */
export type ValueLinks = {
  index: RecordIndex;
  selfId: string;
  onOpen: (id: string) => void;
  /** 配る書き出しでは null（スレッドの ID は文字のまま） */
  threads: LookupThread | null;
  onOpenThread?: OpenThread;
  /** 値を選んだ箇所へのコメントの範囲で包むか（差分の表示でなくサーバーの配信で開いたとき） */
  comments?: boolean;
};

/** 詳細パネルが値の欄のリンクの値を引き渡す */
export const ValueLinksContext = createContext<ValueLinks | null>(null);

export type ValueTextProps = {
  value: string | undefined;
  /** 値のキーのパス（選んだ箇所へのコメントの範囲が、このキーへのコメントを描く） */
  commentKey?: string;
} & Partial<ValueLinks>;

const LinkedValue = ({ source, links, mediaBlocked }: { source: string; links: ValueLinks; mediaBlocked: boolean }) => {
  const { status } = useLibrary("mdmark");
  const host = useRef<HTMLDivElement>(null);
  const { index, selfId, onOpen, threads, onOpenThread } = links;
  useEffect(() => {
    const root = host.current;
    if (root === null || status !== "ready") return undefined;
    const rendered = renderMarkdown(source, { table: true });
    root.replaceChildren(rendered);
    decorateMarkdown({ root: rendered, fold: false });
    linkBody({ root: rendered, index, selfId, onOpen, source, threads, ...(onOpenThread === undefined ? {} : { onOpenThread }) });
    return () => {
      root.replaceChildren();
    };
  }, [status, source, index, selfId, onOpen, threads, onOpenThread]);
  // 録音中は値の中の動画・音声を再生させない（描き直したら当て直す）
  useEffect(() => {
    const root = host.current;
    if (root === null || status !== "ready" || !mediaBlocked) return undefined;
    return blockMedia({ root, onBlockedPlay: blockVoicePlayback });
  }, [status, source, index, selfId, onOpen, threads, onOpenThread, mediaBlocked]);
  if (status === "failed") return <MarkdownBody source={source} fold={false} />;
  return <div ref={host} />;
};

export const ValueText = ({ value, commentKey, index, selfId, onOpen, threads, onOpenThread, comments }: ValueTextProps) => {
  const context = useContext(ValueLinksContext);
  const mediaBlocked = useVoiceMediaBlocked();
  if (value === undefined || value === "") return null;
  const source = withHardBreaks(value);
  const links: ValueLinks | null = index !== undefined && selfId !== undefined && onOpen !== undefined ? { index, selfId, onOpen, threads: threads ?? null, ...(onOpenThread === undefined ? {} : { onOpenThread }), ...(comments === undefined ? {} : { comments }) } : context;
  return links === null ? (
    <MarkdownBody source={source} fold={false} mediaBlocked={mediaBlocked} onBlockedPlay={blockVoicePlayback} />
  ) : commentKey !== undefined && links.comments === true ? (
    <CommentScope id={links.selfId} valueKey={commentKey}>
      <LinkedValue source={source} links={links} mediaBlocked={mediaBlocked} />
    </CommentScope>
  ) : (
    <LinkedValue source={source} links={links} mediaBlocked={mediaBlocked} />
  );
};
