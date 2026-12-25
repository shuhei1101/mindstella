// スレッドの書き込みとレビュー中の書き込みの描いた本文に、項目の ID のボタンとまとまりのリンクを付ける
import { HTML_BLOCK_CLASS } from "@/shared/core/body-links";
import { RECORD_ID_PATTERN } from "@/shared/core/record-ids";
import { type LookupThread, type OpenThread, resolveThreadId } from "@/shared/core/thread-ids";

/** 項目の ID をボタンにしない文字の配置先（コード・リンク・ボタン・図・HTML の本文の枠の中） */
const ITEM_ID_SKIPPED = `pre, code, a, button, figure.diagram, .${HTML_BLOCK_CLASS}`;

/** 引いた先の名前（記録に無ければ null） */
export type LookupTitle = (id: string) => string | null;

/** 本文のリンクの `diff` の引数の値 */
const DIFF_PARAM = /[#&]diff=([^\s&)"'>]+)/g;

/** 書き込みの本文の再描画の要否を判定するために、本文の中の ID のうち記録にあるものと、まとまりのリンクが指す ID と説明を 1 つの文字列にまとめる。ツールチップが出す時に参照するタイトル・状態は含めない */
export const postReferenceKey = ({ body, titles, changeSets, threads }: { body: string; titles: LookupTitle; changeSets: LookupTitle; threads: LookupThread | null }): string => {
  const isLinked = (id: string): boolean => (id.startsWith("TH-") ? threads !== null && resolveThreadId({ id, threads }) !== null : titles(id) !== null);
  const linked = new Set([...body.matchAll(RECORD_ID_PATTERN)].map(([id]) => id).filter(isLinked));
  const sets = new Set([...body.matchAll(DIFF_PARAM)].map(([, value]) => new URLSearchParams({ diff: value ?? "" }).get("diff") ?? ""));
  return JSON.stringify([[...linked], [...sets].flatMap((set) => {
    const summary = changeSets(set);
    return summary === null ? [] : [[set, summary]];
  })]);
};

/** `#` で始まるリンクのうち、記録にあるまとまりを指すものをまとまりのリンクにし、それ以外は中の文字に置き換える */
export const linkChangeSets = ({ root, changeSets, onChangeSet }: { root: HTMLElement; changeSets: LookupTitle; onChangeSet: (id: string) => void }): void => {
  for (const link of root.querySelectorAll<HTMLAnchorElement>("a")) {
    const href = link.getAttribute("href") ?? "";
    if (!href.startsWith("#")) continue;
    // `diff` だけを読み込む（他の引数は無視する）
    const set = new URLSearchParams(href.slice(1)).get("diff");
    const summary = set === null ? null : changeSets(set);
    if (set === null || summary === null) {
      link.replaceWith(...link.childNodes);
      continue;
    }
    link.className = "setlink";
    link.setAttribute("href", `#${new URLSearchParams({ diff: set }).toString()}`);
    link.title = summary;
    link.addEventListener("click", (event) => {
      event.preventDefault();
      onChangeSet(set);
    });
  }
};

/** 描いた本文の文字のうち、記録にある項目の ID をその項目を開くボタンにする（記録に無い ID とスレッドの ID は文字のまま） */
export const buttonizeItemIds = ({ root, titles, onOpen }: { root: HTMLElement; titles: LookupTitle; onOpen: (id: string) => void }): void => {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) => (node.parentElement?.closest(ITEM_ID_SKIPPED) === null ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) nodes.push(node as Text);
  for (const node of nodes) {
    const text = node.textContent;
    const parts: (Node | string)[] = [];
    let last = 0;
    for (const match of text.matchAll(RECORD_ID_PATTERN)) {
      // スレッドの ID は `linkThreadIds` がボタンにする
      if (match[0].startsWith("TH-") || titles(match[0]) === null) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "idlink";
      button.dataset["id"] = match[0];
      button.textContent = match[0];
      button.addEventListener("click", () => {
        onOpen(match[0]);
      });
      parts.push(text.slice(last, match.index), button);
      last = match.index + match[0].length;
    }
    if (parts.length === 0) continue;
    parts.push(text.slice(last));
    node.replaceWith(...parts.filter((part) => part !== ""));
  }
};

/** 描いた本文の文字のうち、記録にあるスレッドの ID と書き込みの ID を、そのスレッドを開くボタンにする */
export const linkThreadIds = ({ root, threads, onOpen }: { root: HTMLElement; threads: LookupThread; onOpen: OpenThread }): void => {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) => (node.parentElement?.closest(ITEM_ID_SKIPPED) === null ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) nodes.push(node as Text);
  for (const node of nodes) {
    const text = node.textContent;
    const parts: (Node | string)[] = [];
    let last = 0;
    for (const match of text.matchAll(RECORD_ID_PATTERN)) {
      const target = match[0].startsWith("TH-") ? resolveThreadId({ id: match[0], threads }) : null;
      if (target === null) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "idlink";
      button.dataset["thread"] = target.threadId;
      if (target.postId !== null) button.dataset["post"] = target.postId;
      button.textContent = match[0];
      button.addEventListener("click", () => {
        onOpen(target);
      });
      parts.push(text.slice(last, match.index), button);
      last = match.index + match[0].length;
    }
    if (parts.length === 0) continue;
    parts.push(text.slice(last));
    node.replaceWith(...parts.filter((part) => part !== ""));
  }
};
