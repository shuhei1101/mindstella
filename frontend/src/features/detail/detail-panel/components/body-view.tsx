// 本文のセクション。mdmark が描いた本文に見出しのリンク・本文のマーカー・図を適用し、差分の表示の間は mdmark の差分と図の差分で描く（React の外部の DOM を `useEffect` の中で組む）
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef } from "react";

import { getLibrary, useLibrary, useLibraryWait, type LibraryName } from "@/shared/adapters/libraries";
import { CommentScope } from "@/features/detail/detail-panel/components/comment-scope";
import { BodyDiffViewSwitch, type BodyDiffView } from "@/shared/components/body-diff-view-switch";
import { LibraryLoading } from "@/shared/components/library-loading";
import { DomHost } from "@/shared/components/dom-host";
import { blockMedia, bodyReferenceKey, destroyMarkdown, DIAGRAM_SOURCE_ATTR, libraryNotice, linkBody, linkHeadings, renderDiagrams, renderMarkdown } from "@/shared/core/body-links";
import { BEFORE_SOURCE_ATTR, decorateDiagrams, drawHtmlBlocks, headingShift, HTML_BODY_ATTR, lowerHeadings, noteBox, replaceChangedRanges, withoutLineMarks } from "@/shared/core/body-render";
import { diffLineParts, type JsDiff, type VersionPair } from "@/shared/core/diff";
import { h } from "@/shared/core/dom-parts";
import { htmlBodyDiff } from "@/shared/core/html-body-diff";
import { isEmbedded } from "@/shared/core/embedded";
import { FRAME_SELECTION_EVENT, htmlFrameElement, type HtmlFrameSelection } from "@/shared/core/html-frame";
import { bodyDocPath, fetchWorkspaceText } from "@/shared/core/includes";
import { decorateMarkdown, type BodyView as BodyDisplay } from "@/shared/core/markdown-decorate";
import { bodyFormatOf, bodyTextOf, docFormatOf, markedBodyOf, type Item, type RecordIndex } from "@/shared/core/records";
import { attachTermTips, scrollToHeading } from "@/shared/core/term-tips";
import { includesQuery } from "@/shared/hooks/preview-queries";
import { useLatest } from "@/shared/hooks/use-latest";
import { useThreadLinks } from "@/shared/hooks/use-thread-links";
import { bodySectionMemory } from "@/shared/stores/prefs-store";
import { blockVoicePlayback, useVoiceMediaBlocked } from "@/shared/stores/voice-store";

import classes from "./body-view.module.css";

const NOTE_BODY_UNAVAILABLE = "本文の差分を出せません。書き換えの後に、本文のファイルが直接書き換えられています。今の本文を出しています。";
const NOTE_BODY_TOO_LARGE = "本文の差分を出せません。書き換えが大きく、差分を計算しきれませんでした。今の本文を出しています。";

/** 本文を描くために読み込みを待つライブラリ */
const librariesToDraw = ({ html, comparing }: { html: boolean; comparing: boolean }): LibraryName[] => [...(html ? [] : (["mdmark"] as const)), ...(comparing ? (["jsdiff"] as const) : [])];

/** 「描いた結果」の差分で描く、選んだ時点の本文（差分を描かないときと「原文の差分」では undefined） */
const renderedBaseOf = ({ base, tooLarge, view }: { base: string | null; tooLarge: boolean; view: BodyDiffView }): string | undefined => (base !== null && !tooLarge && view === "rendered" ? base : undefined);

type BodyViewProps = {
  label: string;
  item: Item;
  /** 開いている項目（本文のマーカーから自分を除く） */
  id: string;
  index: RecordIndex;
  source: string;
  versions: VersionPair | null;
  /** 差分の時点を選んでいるか（変更の無い資料では `versions` が null になるため別に受ける）。真の間は本文の状態を保存も復元もしない */
  diffShown: boolean;
  /** Markdown の本文の差分の見せ方 */
  view: BodyDiffView;
  /** 見せ方を選んだ回数。押している方を押し直したときも変わり、描き直す */
  viewNonce: number;
  display: BodyDisplay;
  heading: string | undefined;
  onOpen: (id: string) => void;
  onHeading: (slug: string | undefined) => void;
  onChangeSet: (id: string) => void;
  onView: (view: BodyDiffView) => void;
  onDiagram: (figure: { svg: SVGElement; source: string | null; beforeSource: string | null; notes: string | null; framed: boolean }) => void;
};

export const BodyView = ({ label, item, id, index, source, versions, diffShown, view, viewNonce, display, heading, onOpen, onHeading, onChangeSet, onView, onDiagram }: BodyViewProps) => {
  const mdmark = useLibrary("mdmark").status;
  const jsdiffStatus = useLibrary("jsdiff").status;
  const mermaidStatus = useLibrary("mermaid").status;
  const { threads, onOpenThread } = useThreadLinks();
  const html = docFormatOf({ item, state: index.data.external_docs?.[item.id] }) === "html";
  const current = bodyTextOf({ data: index.data, item });
  const comparing = versions !== null && versions.before !== null && !versions.trimmed;
  const before = comparing ? versions.beforeBody : null;
  // 本文は、描くために使用するライブラリの読み込みの結果が決まってから 1 回で描く（途中では、計算しきれない大きな差分かを判定できない）
  const waitingSince = useLibraryWait(librariesToDraw({ html, comparing }));
  /** 選んだ時点の本文（今の本文と違うときだけ。同じか、jsdiff を読み込めないときは色を付けずに描く） */
  const base = comparing && jsdiffStatus !== "failed" && before !== null && before !== source ? before : null;
  // 行の差分を計算しきれない書き換えは、差分も切り替えも出さずに今の本文を描く。時間で打ち切る計算は、やり直すと結果が変わる場合があるため、1 回の結果を切り替え・通知・描き方で共有する
  const waiting = waitingSince !== null;
  const tooLarge = useMemo(() => !html && !waiting && base !== null && diffLineParts({ before: base, after: source, jsdiff: getLibrary("jsdiff") as JsDiff }) === null, [html, waiting, base, source]);
  // 資料の本文の取り込み先（ワークスペースの Markdown の本文だけ。配る書き出しは取得しない）。取得の間と失敗したときは取り込み先を指定せずに描く
  const docPath = html || item.body === undefined ? null : bodyDocPath(item.body);
  const loaded = useQuery({ ...includesQuery({ markdown: source, docPath: docPath ?? "", load: fetchWorkspaceText }), enabled: docPath !== null });
  // 取り込みのマーカーが無い本文（取得の結果が空）は、取得の前と同じく描き直さない
  const included = docPath === null || loaded.data === undefined || Object.keys(loaded.data).length === 0 ? undefined : loaded.data;
  // ライブラリの読み込みでは描き直さない（描き直すと、開いた目次・ツールチップが閉じる）。jsdiff は差分の表示だけが使用する。
  // mermaid は `renderDiagrams` が待つ。mdmark を読み込めずに原文を出すときだけ、読み込めなかったライブラリの名前を通知に出すため、状態で描き直す
  const jsdiff = comparing ? jsdiffStatus : null;
  const mermaid = !html && mdmark === "failed" && source.includes("```mermaid") ? mermaidStatus : null;
  /** 行のマーカー付きの HTML の本文 */
  const marks = html ? markedBodyOf({ data: index.data, item }) : undefined;
  /** 「描いた結果」の差分で描く、選んだ時点の本文 */
  const renderedBase = renderedBaseOf({ base, tooLarge, view });
  // 本文が参照するものが変わったときだけ描き直す（索引とスレッドの検索は、どの記録・スレッドが変わっても全体が替わる）
  const referenceKey = useMemo(
    () => (html || mdmark !== "ready" ? "" : bodyReferenceKey({ source, includes: included, base: renderedBase, index, selfId: id, threads })),
    [html, mdmark, source, included, renderedBase, index, id, threads],
  );
  // 描き直さない間に替わった操作の関数・索引・スレッドを、押したとき・ツールチップを出すときに参照する
  const latest = useLatest({ index, threads, onOpen, onHeading, onChangeSet, onDiagram });
  // eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
  const create = useCallback((host: HTMLElement) => {
    const wrapper = h({ tag: "div" });
    const notes: HTMLElement[] = [];
    if (comparing && jsdiff !== "ready") notes.push(libraryNotice({ names: ["jsdiff"], what: "本文と図の差分" }));
    else if (comparing && before === null) notes.push(noteBox(NOTE_BODY_UNAVAILABLE));
    if (html) {
      const lined = source === current && marks !== undefined;
      const drawn = lined ? marks : source;
      let content: HTMLElement | null = null;
      if (comparing && jsdiff === "ready" && before !== null && before !== source) {
        content = htmlBodyDiff({ before, after: source, marked: drawn, beforeFormat: bodyFormatOf(versions.before?.body) === "md" ? "md" : "html" });
        if (content === null) notes.push(noteBox(NOTE_BODY_TOO_LARGE));
      }
      // 選んだ範囲は、下端のコメントの入力（`DetailComments`）が文書で受ける。差分の時点を選んでいる間は、今の本文と異なる場合があるため通知しない
      const notify = (selection: HtmlFrameSelection | null): void => {
        frame.dispatchEvent(new CustomEvent(FRAME_SELECTION_EVENT, { detail: selection, bubbles: true }));
      };
      const frame = content ?? htmlFrameElement({ source: drawn, selectable: !isEmbedded() && !diffShown, on: { select: notify, clear: () => { notify(null); } } });
      if (frame instanceof HTMLIFrameElement) frame.setAttribute(HTML_BODY_ATTR, "");
      wrapper.append(...notes, frame);
      return { node: wrapper };
    }
    // 選んだ時点から変わった本文は、「描いた結果」を比較元の Markdown の色分け、「原文の差分」を取り出し元の行の差分で描く
    if (tooLarge) notes.push(noteBox(NOTE_BODY_TOO_LARGE));
    const options = base === null || tooLarge ? {} : view === "source" ? { diffSource: { docId: item.id, before: base, after: source } } : { base };
    // 資料の本文の見出しは mdmark の右側の目次で並べる
    // 本文の区画（文書に入った入れ物）に配置してから描き、mdmark の右側の目次が区画のスクロールに合わせて位置を決めるようにする
    const root = renderMarkdown({ source, ...options, sideToc: true, host, ...(included === undefined ? {} : { includes: included }), ...(diffShown ? {} : { stateKey: id }) });
    lowerHeadings({ root, shift: headingShift({ roots: [root] }) });
    if (renderedBase !== undefined) replaceChangedRanges({ root, before: renderedBase, after: source });
    if (source !== current) withoutLineMarks(root);
    const link = ({ target, text }: { target: HTMLElement; text: string }): void => {
      linkHeadings({
        root: target,
        onHeading: (slug) => {
          scrollToHeading({ root: target, slug });
          latest.current.onHeading(slug);
        },
        onChangeSet: (set) => { latest.current.onChangeSet(set); },
      });
      // 本文のマーカーと ID のリンクは、mdmark の単語の照合で付ける
      if (mdmark === "ready") linkBody({ root: target, index, selfId: id, onOpen: (itemId) => { latest.current.onOpen(itemId); }, source: text, threads, onOpenThread });
      drawHtmlBlocks(target);
    };
    link({ target: root, text: source });
    // 「原文の差分」だけは畳めない。描いた結果の差分は畳め、変更を含むセクションは開いた状態で描く
    decorateMarkdown({ root, display, fold: !(base !== null && !tooLarge && view === "source"), ...(diffShown ? {} : { memory: bodySectionMemory(id) }) });
    attachTermTips({ root, latest: () => latest.current, onOpen: (itemId) => { latest.current.onOpen(itemId); } });
    const drawn = renderDiagrams(root);
    if (renderedBase !== undefined) {
      void drawn.then(() => {
        if (root.isConnected) decorateDiagrams({ root, before: renderedBase });
      });
    }
    const onDiagramTool = (event: Event): void => {
      const button = (event.target as Element).closest<HTMLElement>("[data-act]");
      const figure = button?.closest<HTMLElement>(".diagram");
      if (button === null || figure === null || figure === undefined) return;
      const act = button.dataset["act"];
      if (act === "diagram-zoom") {
        const svg = figure.querySelector<SVGElement>(".mermaid svg");
        const notes = figure.querySelector(":scope > .df-notes");
        const beforeSource = figure.getAttribute(BEFORE_SOURCE_ATTR);
        if (svg !== null) latest.current.onDiagram({ svg, source: figure.querySelector(`[${DIAGRAM_SOURCE_ATTR}]`)?.getAttribute(DIAGRAM_SOURCE_ATTR) ?? null, beforeSource, notes: beforeSource === null || notes === null ? null : notes.outerHTML, framed: beforeSource !== null && figure.classList.contains("df-frame") });
      } else if (act === "diagram-raw") {
        const pressed = button.getAttribute("aria-pressed") !== "true";
        button.setAttribute("aria-pressed", String(pressed));
        figure.querySelector<HTMLElement>(".mermaid")?.toggleAttribute("hidden", pressed);
        figure.querySelector<HTMLElement>(".dg-raw")?.toggleAttribute("hidden", !pressed);
      } else if (act === "diagram-copy") {
        void navigator.clipboard.writeText(figure.querySelector(`[${DIAGRAM_SOURCE_ATTR}]`)?.getAttribute(DIAGRAM_SOURCE_ATTR) ?? "");
      }
    };
    wrapper.addEventListener("click", onDiagramTool);
    wrapper.append(...notes, root);
    // 文書に入れた後に、見出しへスクロールする
    const frame = requestAnimationFrame(() => {
      // 「原文の差分」は見出しを描かないため、スクロールせず見出しの指定を残す
      if (heading === undefined || (base !== null && !tooLarge && view === "source")) return;
      if (!scrollToHeading({ root, slug: heading })) latest.current.onHeading(undefined);
    });
    return {
      node: wrapper,
      destroy: () => {
        cancelAnimationFrame(frame);
        destroyMarkdown(root);
      },
    };
    // heading の変更では描き直さない（見出しのリンクがスクロールする）。索引とスレッドの検索は `referenceKey` と `marks` が代わりに変わる。
    // 描くときは、`referenceKey` が変わった描画の索引とスレッドの検索を使用する（`DomHost` の effect が先に動くため、`latest` はまだ前の値の場合がある）
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mdmark, jsdiff, mermaid, html, source, current, comparing, before, base, tooLarge, diffShown, view, renderedBase, viewNonce, display, marks, referenceKey, id, item.id, item.body, onOpenThread, included, latest]);
  // 録音中は本文の動画・音声を再生させない（`DomHost` が描き直したら当て直す）
  const mediaBlocked = useVoiceMediaBlocked();
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    const root = section.current;
    if (root === null || !mediaBlocked) return undefined;
    return blockMedia({ root, onBlockedPlay: blockVoicePlayback });
  }, [create, mediaBlocked]);
  return (
    <section ref={section} data-body-view className={classes.section}>
      <h3 className={classes.heading}>{label}</h3>
      {base !== null && !html && !tooLarge ? <BodyDiffViewSwitch view={view} onChange={onView} /> : null}
      {waitingSince !== null ? (
        <LibraryLoading startedAt={waitingSince} />
      ) : html || comparing || isEmbedded() ? (
        <DomHost create={create} />
      ) : (
        <CommentScope id={id} valueKey={null}>
          <DomHost create={create} />
        </CommentScope>
      )}
    </section>
  );
};
