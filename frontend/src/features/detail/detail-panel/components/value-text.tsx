// Markdown で描く値。描いた後に本文と同じく、本文のマーカー・項目の ID・スレッドの ID のリンクと、ツールチップを付ける
import { createContext, useCallback, useContext, useEffect, useMemo } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { MarkdownBody } from "@/shared/components/markdown-body";
import { blockMedia, bodyReferenceKey, destroyMarkdown, linkBody, renderMarkdown, withHardBreaks } from "@/shared/core/body-links";
import { decorateMarkdown } from "@/shared/core/markdown-decorate";
import type { RecordIndex } from "@/shared/core/records";
import { attachTermTips } from "@/shared/core/term-tips";
import type { LookupThread, OpenThread } from "@/shared/core/thread-ids";
import { useDrawnNode, type CreateNode } from "@/shared/hooks/use-drawn-node";
import { useLatest } from "@/shared/hooks/use-latest";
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

type ValueTextProps = {
  value: string | undefined;
  /** 値のキーのパス（選んだ箇所へのコメントの範囲が、このキーへのコメントを描く） */
  commentKey?: string;
} & Partial<ValueLinks>;

const LinkedValue = ({ source, links, mediaBlocked }: { source: string; links: ValueLinks; mediaBlocked: boolean }) => {
  const { status } = useLibrary("mdmark");
  const { index, selfId, threads } = links;
  // 操作の関数は詳細パネルが描くたびに替わるため、値を描き直さずに押したときの最新の関数を呼ぶ。ツールチップにも、出すときの最新の索引とスレッドを使用する
  const latest = useLatest(links);
  // 値が参照するものが変わったときだけ描き直す（索引とスレッドの検索は、どの記録・スレッドが変わっても全体が替わる）
  const referenceKey = useMemo(() => (status === "ready" ? bodyReferenceKey({ source, index, selfId, threads }) : ""), [status, source, index, selfId, threads]);
  const create = useCallback<CreateNode>(() => {
    const rendered = renderMarkdown({ source, table: true });
    decorateMarkdown({ root: rendered, fold: false });
    linkBody({ root: rendered, index, selfId, onOpen: (id) => { latest.current.onOpen(id); }, source, threads, onOpenThread: (target) => { latest.current.onOpenThread?.(target); } });
    attachTermTips({ root: rendered, latest: () => latest.current, onOpen: (id) => { latest.current.onOpen(id); } });
    return { node: rendered, destroy: () => { destroyMarkdown(rendered); } };
    // 索引とスレッドの検索は `referenceKey` が代わりに変わる。描くときは、`referenceKey` が変わった描画の値を使用する（`latest` はまだ前の値の場合がある）
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source, selfId, referenceKey, latest]);
  const host = useDrawnNode(status === "ready" ? create : null);
  // 録音中は値の中の動画・音声を再生させない（描き直したら当て直す）
  useEffect(() => {
    const root = host.current;
    if (root === null || status !== "ready" || !mediaBlocked) return undefined;
    return blockMedia({ root, onBlockedPlay: blockVoicePlayback });
  }, [host, status, create, mediaBlocked]);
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
