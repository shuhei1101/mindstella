// 書き込みの本文。段落の中の改行を強制改行にして Markdown として描き、表は幅に収まらないときにその中だけ横にスクロールさせ、項目の ID をその項目を開くボタン、記録にあるまとまりを指すリンクをまとまりのリンクにする。mdmark を読み込めないときは本文を文字のまま改行を保って出す
import { useCallback } from "react";

import { useLibrary } from "@/shared/adapters/libraries";
import { destroyMarkdown, renderDiagrams, renderMarkdown, withHardBreaks } from "@/shared/core/body-links";
import { drawHtmlBlocks, withoutLineMarks } from "@/shared/core/body-render";
import { decorateMarkdown } from "@/shared/core/markdown-decorate";
import { buttonizeItemIds, linkChangeSets, linkThreadIds, postReferenceKey, type LookupTitle } from "@/shared/core/post-links";
import type { RecordIndex } from "@/shared/core/records";
import { attachTermTips } from "@/shared/core/term-tips";
import type { LookupThread, OpenThread } from "@/shared/core/thread-ids";
import { useDrawnNode, type CreateNode } from "@/shared/hooks/use-drawn-node";
import { useLatest } from "@/shared/hooks/use-latest";

import classes from "./post-body.module.css";

type PostBodyProps = {
  body: string;
  titles?: LookupTitle | undefined;
  changeSets?: LookupTitle | undefined;
  /** 記録の索引。引き渡すと、項目の ID のボタンに乗せる・フォーカスしたときに項目のツールチップを出す */
  index?: RecordIndex | null;
  id?: string;
  className?: string;
  onOpenItem?: ((id: string) => void) | undefined;
  onOpenChangeSet?: ((id: string) => void) | undefined;
  /** 記録にあるスレッドの引き方。引き渡すと、本文のスレッドの ID と書き込みの ID をそのスレッドを開くボタンにする */
  threadTitles?: LookupThread | null | undefined;
  onOpenThread?: OpenThread | undefined;
};

const noTitle: LookupTitle = () => null;

export const PostBody = ({ body, titles = noTitle, changeSets = noTitle, index = null, id, className, onOpenItem, onOpenChangeSet, threadTitles = null, onOpenThread }: PostBodyProps) => {
  const { status } = useLibrary("mdmark");
  // 操作の関数は使用する側が描くたびに替わるため、本文を描き直さずに最新の関数を呼ぶ（描き直すと、押したボタンが画面から無くなる）
  const latest = useLatest({ index, threads: threadTitles, onOpenItem, onOpenChangeSet, onOpenThread });
  // 本文が参照するものが変わったときだけ描き直す（検索の関数と索引は、どの記録・スレッドが変わっても替わる）
  const referenceKey = postReferenceKey({ body, titles, changeSets, threads: threadTitles });
  const indexed = index !== null;
  const create = useCallback<CreateNode>(() => {
    // 描いた本文に、ボタンとリンクを付ける
    const rendered = withoutLineMarks(renderMarkdown({ source: withHardBreaks(body), table: false }));
    // 図は、読み込みと描画が終わるのを待たずに本文を出す（終わると図の入れ物だけが変わる）。`html` のコードブロックは枠に置き換える
    void renderDiagrams(rendered);
    drawHtmlBlocks(rendered);
    wrapTables(rendered);
    decorateMarkdown({ root: rendered, fold: false });
    const openItem = (item: string): void => { latest.current.onOpenItem?.(item); };
    linkChangeSets({ root: rendered, changeSets, onChangeSet: (set) => { latest.current.onOpenChangeSet?.(set); } });
    buttonizeItemIds({ root: rendered, titles, onOpen: openItem });
    if (threadTitles !== null) linkThreadIds({ root: rendered, threads: threadTitles, onOpen: (target) => { latest.current.onOpenThread?.(target); } });
    if (indexed) attachTermTips({ root: rendered, latest: () => latest.current, onOpen: openItem });
    return { node: rendered, destroy: () => { destroyMarkdown(rendered); } };
    // 検索の関数は `referenceKey` が代わりに変わる。描くときは、`referenceKey` が変わった描画の値を使用する（`latest` はまだ前の値の場合がある）
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [body, referenceKey, indexed, latest]);
  const host = useDrawnNode(status === "ready" ? create : null);
  // 読み込めない・読み込み中は文字のまま改行を保って出す
  if (status !== "ready") {
    return (
      <p id={id} data-part="body" className={`${classes.text} ${className ?? ""}`}>
        {body}
      </p>
    );
  }
  return <div id={id} ref={host} data-part="body" className={`${classes.rendered} ${className ?? ""}`} />;
};

/** 表を、幅に収まらないときにその中だけ横にスクロールする入れ物で包む */
const wrapTables = (root: HTMLElement): void => {
  for (const table of root.querySelectorAll("table")) {
    const scroller = document.createElement("div");
    scroller.className = `post-table-scroll ${classes.tableScroll}`;
    table.replaceWith(scroller);
    scroller.append(table);
  }
};
