// Markdown の本文（部品設計『Markdownの本文.tsx』）。mdmark で描いた本文（`tables` なら mdmark の表の機能で描く表・図の入れ物つき、`sideToc` なら右側の目次つき）を `useEffect` の中で配置し、見せ方を適用する。`base` を指定すると、選んだ時点の本文と比べた mdmark の差分で描く
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useLibrary, useLibraryWait } from "@/shared/adapters/libraries";
import { LibraryLoading } from "@/shared/components/library-loading";
import { blockMedia, renderMarkdown } from "@/shared/core/body-links";
import type { BodyDiffView } from "@/shared/components/body-diff-view-switch";
import { decorateMarkdown, BODY_VIEW_DEFAULT, type BodyView } from "@/shared/core/markdown-decorate";
import { includesQuery } from "@/shared/hooks/preview-queries";
import { bodySectionMemory } from "@/shared/stores/prefs-store";

import classes from "./markdown-body.module.css";

/** 原文の差分の取り出し元に引き渡す文書の ID */
const DIFF_DOC_ID = "body";

export type MarkdownBodyProps = {
  source: string;
  display?: BodyView;
  fold?: boolean;
  tables?: boolean;
  base?: string;
  diffView?: BodyDiffView;
  sideToc?: boolean;
  /** 録音中・一時停止中か。真の間は動画・音声を再生させない */
  mediaBlocked?: boolean;
  /** `mediaBlocked` の間に再生を押したとき */
  onBlockedPlay?: () => void;
  /** 本文の状態のキー。指定すると、変えた表・タブ・開閉などを同じブラウザのタブの間保存し、同じキーで描いたときに復元する */
  stateKey?: string;
  /** 取り込みのマーカーが指す取り込み先を取得するときの、本文のファイルのパスと取得の関数。省くと取り込み先を取得しない */
  includes?: MarkdownIncludes;
  /** mdmark を待つ間に、読み込み中の表示を出すか */
  showLoading?: boolean;
};

/** 取り込み先の取得に要るもの */
type MarkdownIncludes = { docPath: string; load: (path: string) => Promise<string | null> };

/** 取り込み先を取得してから Markdown の本文を描く（取得の間と失敗したときは取り込み先を指定せずに描く） */
const IncludedMarkdownBody = ({ includes, ...props }: Omit<MarkdownBodyProps, "includes"> & { includes: MarkdownIncludes }) => {
  const loaded = useQuery(includesQuery({ markdown: props.source, docPath: includes.docPath, load: includes.load }));
  // 取り込みのマーカーが無い本文（取得の結果が空）は、取得の前と同じく描き直さない
  const included = loaded.data === undefined || Object.keys(loaded.data).length === 0 ? undefined : loaded.data;
  return <RenderedMarkdownBody {...props} {...(included === undefined ? {} : { included })} />;
};

export const MarkdownBody = ({ includes, ...props }: MarkdownBodyProps) => {
  return includes === undefined ? <RenderedMarkdownBody {...props} /> : <IncludedMarkdownBody {...props} includes={includes} />;
};

const RenderedMarkdownBody = ({
  source,
  display = BODY_VIEW_DEFAULT,
  fold = true,
  tables = true,
  base,
  diffView = "rendered",
  sideToc = false,
  mediaBlocked = false,
  onBlockedPlay,
  stateKey,
  included,
  showLoading = false,
}: Omit<MarkdownBodyProps, "includes"> & { included?: Record<string, string> }) => {
  const { status } = useLibrary("mdmark");
  const waitingSince = useLibraryWait(showLoading ? ["mdmark"] : []);
  const host = useRef<HTMLDivElement>(null);
  const blockedPlay = useRef(onBlockedPlay);
  useEffect(() => {
    blockedPlay.current = onBlockedPlay;
  }, [onBlockedPlay]);
  useEffect(() => {
    const root = host.current;
    if (root === null || status !== "ready") return undefined;
    // 描いた本文（mdmark が根に付けた見た目の属性ごと）を部品の要素へ配置し、見せ方を適用する
    // 選んだ時点と同じ本文は色を付けずに描く
    const diff = base === undefined || base === source ? {} : diffView === "source" ? { diffSource: { docId: DIFF_DOC_ID, before: base, after: source } } : { base };
    const rendered = renderMarkdown(source, { table: tables, sideToc, ...diff, ...(included === undefined ? {} : { includes: included }), ...(stateKey === undefined ? {} : { stateKey }) });
    root.replaceChildren(rendered);
    decorateMarkdown({ root: rendered, display, fold, ...(stateKey === undefined ? {} : { memory: bodySectionMemory(stateKey) }) });
    return () => {
      root.replaceChildren();
    };
  }, [status, source, display, fold, tables, base, diffView, sideToc, included, stateKey]);
  // 録音中は描いた本文の動画・音声を再生させない（描き直したら当て直す）
  useEffect(() => {
    const root = host.current;
    if (root === null || status !== "ready" || !mediaBlocked) return undefined;
    return blockMedia({ root, onBlockedPlay: () => blockedPlay.current?.() });
  }, [status, source, display, fold, tables, base, diffView, sideToc, included, stateKey, mediaBlocked]);
  if (status === "failed") {
    return (
      <div>
        <p className={classes.fallbackNote}>mdmark を読み込めないため、本文を原文のまま出しています。</p>
        <pre className={classes.fallbackSource}>{source}</pre>
      </div>
    );
  }
  if (waitingSince !== null) return <LibraryLoading startedAt={waitingSince} />;
  return <div ref={host} />;
};
