// 差分の表示の計算。変更履歴で選んだ時点からマーカーを付ける項目を決め、項目の `history` から前のバージョンを組み立て、本文・記法の行と図の要素を比べる。DOM は描かない
import type * as JsDiffModule from "diff";

import { embeddedHtmlRanges } from "@/shared/core/body-links";
import { formatJst } from "@/shared/core/format";
import { getLibrary } from "@/shared/adapters/libraries";
import { kindOfId, type Kind } from "@/shared/core/kinds";
import { compareIds, type BodyDiffHunk, type Changes, type HistoryEntry, type Item, type RemovedItem } from "@/shared/core/records";

/** 読み込んだ jsdiff */
export type JsDiff = Pick<typeof JsDiffModule, "diffLines" | "diffWords" | "diffArrays">;

/** 変更履歴で選んだ時点と、その時点でマーカーを付ける項目 */
export type DiffPoint = {
  /** `pending`・まとまりの ID */
  sel: string;
  /** 札と詳細パネルに出す名前 */
  name: string;
  /** 日時（JST） */
  sub: string;
  /** 新規のマーカーを付ける ID（`removed` にある ID は入れない） */
  added: Set<string>;
  /** 変更のマーカーを付ける ID（`added`・`removed` にある ID は入れない） */
  changed: Set<string>;
  /** この時点の変更履歴の始まりの `seq`（これより大きい `seq` を戻す） */
  fromSeq: number;
  /** この時点の末尾の `seq`。null は今まで（`pending`） */
  untilSeq: number | null;
  /** 削除した項目（ID → 削除した項目）。まとまり・`pending` の `removed` を合わせたもの */
  removed: Map<string, RemovedItem>;
};

/** 選んだ時点の前と後の項目・本文と、組み立てられなかったこと */
export type VersionPair = {
  /** 前のバージョンの項目。組み立てられないとき null */
  before: Item | null;
  /** 後のバージョンの項目（古いまとまりなら、そのまとまりの直後の構造） */
  after: Item;
  /** 前の本文。本文を持たなければ空文字列、組み立てられないとき null */
  beforeBody: string | null;
  /** 後の本文 */
  afterBody: string;
  /** その時点の変更履歴が、保持する回数を超えて消えている */
  trimmed: boolean;
  /** `body_diff` の `now` が適用する先の行と合わなかった */
  bodyUnavailable: boolean;
};

/** 行の差分の 1 つ（同じ・追加した・削除した行のまとまり） */
export type LinePart = {
  kind: "same" | "added" | "removed";
  /** 行（改行を含まない） */
  lines: string[];
};

/** 単語の差分の 1 つ（変えた行の対の片方の文字の、同じ・追加した・削除した部分）。前の側は `same`・`removed`、今の側は `same`・`added` だけを持つ */
export type InlinePart = {
  kind: "same" | "added" | "removed";
  /** 部分の文字 */
  text: string;
};

/** 単語の差分。変えた行の対の前と今を、それぞれの文字の頭からの部分の並びにしたもの */
export type InlineDiff = {
  /** 前の文字の部分。`text` をつなぐと前の文字に戻る */
  before: InlinePart[];
  /** 今の文字の部分。`text` をつなぐと今の文字に戻る */
  after: InlinePart[];
};

/** 図の差分。今のバージョンの図で色を付ける要素と、削除したものの名前 */
export type DiagramDiff = {
  /** 追加したノード・辺の要素（sequenceDiagram はメッセージの文字の要素） */
  added: Element[];
  /** 文字が変わったノード・辺の要素 */
  changed: Element[];
  /** 前にだけあるノード・辺の文字（「削除したもの」に並べる） */
  removed: string[];
};

/** `Diff.diffLines` に引き渡す `timeout`（ミリ秒）。切り替えの 200ms のうち、図の描画に使用した残りを本文 1 つの差分に充てる */
export const LINE_DIFF_TIMEOUT_MS = 40;

/** 変えた行の対で、同じ部分の文字数を 2 つのうち短い方の文字数で割った値がこれに満たないとき、単語の面を付けない（ほとんど書き換えた行は、単語の面が行のほぼ全体に付いて行の面と見分けられない） */
const WORD_PAIR_MIN_SAME_RATIO = 0.5;

/** `Diff.diffArrays`（sequenceDiagram のメッセージの並び）に引き渡す `timeout`（ミリ秒） */
const ARRAY_DIFF_TIMEOUT_MS = 20;

/** ノード・辺に色を付ける mermaid の図の種類（記法の 1 行目の単語）。それ以外は図の枠に色を付ける */
export const COLORED_DIAGRAM_TYPES: readonly string[] = [
  "flowchart",
  "graph",
  "sequenceDiagram",
  "classDiagram",
  "erDiagram",
  "stateDiagram-v2",
];

/** 「今回の差分」の名前 */
const TURN_NAME = "今回の差分";

/** 画面設計『変更履歴.tsx』の「今回の差分」の行の説明。送信の前・送信の後に書き換えが無い・ある で分ける */
export const turnSub = ({ turnAt, count }: { turnAt: string | null; count: number }): string => {
  if (turnAt === null) return "送信の前のため、最初からの書き換え";
  return count === 0 ? `${formatJst(turnAt)} の送信より後の書き換えはありません` : `${formatJst(turnAt)} の送信より後の書き換え`;
};

/** 「まだまとめていない変更」の名前と補足 */
const PENDING_NAME = "まだまとめていない変更";
const PENDING_SUB = "AI がまだ区切っていない書き換え";

/** 選んだ時点の名前・補足・マーカー・範囲から、時点を組み立てる */
const buildPoint = ({
  sel,
  name,
  sub,
  groups,
  fromSeq,
  untilSeq,
}: {
  sel: string;
  name: string;
  sub: string;
  groups: { added: string[]; changed: string[]; removed?: RemovedItem[] }[];
  fromSeq: number;
  untilSeq: number | null;
}): DiffPoint => {
  // `removed` を持たないまとまりは、何も追加しない
  const removed = new Map(groups.flatMap((group) => group.removed ?? []).map((item) => [item.id, item]));
  // 合わせた範囲で追加して削除した項目は、削除した項目としてだけ出す
  const added = new Set(groups.flatMap((group) => group.added).filter((id) => !removed.has(id)));
  // 追加した項目は、変えても変更のマーカーにしない
  const changed = new Set(
    groups.flatMap((group) => group.changed).filter((id) => !added.has(id) && !removed.has(id)),
  );
  return { sel, name, sub, added, changed, fromSeq, untilSeq, removed };
};

/** 選んだ時点で削除した項目のうち、その画面の種類のものを ID の順に返却する。時点が null のときは空 */
export const removedOf = ({ point, kind }: { point: DiffPoint | null; kind: Kind }): RemovedItem[] => {
  if (point === null) return [];
  return [...point.removed.values()]
    .filter((item) => item.kind === kind)
    .sort((a, b) => compareIds(a.id, b.id));
};

/** 選んだ時点の識別子から、マーカーを付ける項目と変更履歴の範囲を決める。差分を出さないとき（まとまりの ID でない値を含む）は null */
export const resolveDiffPoint = ({ changes, sel }: { changes: Changes; sel: string | null }): DiffPoint | null => {
  if (sel === null) return null;
  const sets = changes.sets;
  // 先頭のまとまりまでの変更履歴（それより後がまだまとめていない分）
  const latestSeq = sets[0]?.until_seq ?? 0;
  if (sel === "turn") {
    // 今回の差分: 送信より後のまとまりと、まだまとめていない変更を合わせる（変更が無くても選べる）
    const turnSeq = changes.turn_seq ?? 0;
    const groups = [...sets.filter((set) => set.until_seq > turnSeq), changes.pending];
    const point = buildPoint({ sel, name: TURN_NAME, sub: "", groups, fromSeq: turnSeq, untilSeq: null });
    return { ...point, sub: turnSub({ turnAt: changes.turn_at ?? null, count: point.added.size + point.changed.size + point.removed.size }) };
  }
  if (sel === "pending") {
    // まだまとめていない変更が無い
    const pending = changes.pending;
    if (pending.added.length === 0 && pending.changed.length === 0 && (pending.removed ?? []).length === 0) return null;
    return buildPoint({ sel, name: PENDING_NAME, sub: PENDING_SUB, groups: [changes.pending], fromSeq: latestSeq, untilSeq: null });
  }
  const position = sets.findIndex((set) => set.id === sel);
  // 記録に無いまとまり
  if (position < 0) return null;
  const set = sets[position];
  if (set === undefined) return null;
  return buildPoint({
    sel,
    name: set.summary,
    sub: formatJst(set.at),
    groups: [set],
    fromSeq: sets[position + 1]?.until_seq ?? 0,
    untilSeq: set.until_seq,
  });
};

/** サーバーが本文を行に分けるのと同じ分け方（Python の `splitlines`）で、本文を行の並びにする */
const bodyLines = (text: string): string[] => {
  // Python の splitlines と同じ区切り
  // eslint-disable-next-line no-control-regex -- 区切りの制御文字をそのまま書き込む
  const lines = text.split(/\r\n|[\n\r\v\f\u001c\u001d\u001e\u0085\u2028\u2029]/);
  // 末尾の改行で出る空の最後の要素は、行ではない
  if (lines.at(-1) === "") lines.pop();
  return lines;
};

/** 本文に差分を後ろの箇所から適用して前の本文にする。`now` が適用する先の行と合わなければ null */
const applyBodyDiff = ({ text, hunks }: { text: string; hunks: BodyDiffHunk[] }): string | null => {
  const lines = bodyLines(text);
  for (const hunk of [...hunks].sort((a, b) => b.line - a.line)) {
    const start = hunk.line - 1;
    const end = start + hunk.now.length;
    // 適用する先が本文の範囲を出るか、`now` と違う
    if (end > lines.length || hunk.now.some((line, offset) => lines[start + offset] !== line)) return null;
    lines.splice(start, hunk.now.length, ...hunk.before);
  }
  return lines.length > 0 ? `${lines.join("\n")}\n` : "";
};

/** 項目のバージョン（キーと本文）。変更履歴を適用する途中の構造 */
type Version = { item: Item; body: string | null };

/** 変更履歴の 1 回分をバージョンに適用する（前に無かったキーは削除し、本文は差分で戻す）。本文を戻せなかったら本文を null にする */
const undoEntry = ({ version, entry }: { version: Version; entry: HistoryEntry }): Version => {
  const item: Record<string, unknown> = { ...version.item };
  let body = version.body;
  for (const [key, value] of Object.entries(entry.before)) {
    // 本文の名前は項目に残し、本文は差分で戻す
    if (key === "body") {
      // 本文を初めて追加した回: 前は本文が無い
      if (value === null) body = "";
      // 資料の本文の形式を替えた回: 前の形式のファイル名に戻す
      else if (typeof value === "string") item["body"] = value;
      continue;
    }
    if (value === null) Reflect.deleteProperty(item, key);
    else item[key] = value;
  }
  if (entry.body_diff !== undefined && body !== null) body = applyBodyDiff({ text: body, hunks: entry.body_diff });
  return { item: item as Item, body };
};

/** 今の項目と本文に `history` を新しい順に適用し、選んだ時点の前後のバージョンを作る */
export const buildVersions = ({ item, body, point }: { item: Item; body: string; point: DiffPoint }): VersionPair => {
  const history = [...(item.history ?? [])].sort((a, b) => b.seq - a.seq);
  let after: Version = { item, body };
  let before: Version = { item, body };
  let inRange = false;
  for (const entry of history) {
    // 後のバージョン: 選んだ時点の終わりより後の変更履歴を戻した構造
    if (point.untilSeq !== null && entry.seq > point.untilSeq) after = undoEntry({ version: after, entry });
    if (entry.seq <= point.fromSeq) continue;
    before = undoEntry({ version: before, entry });
    if (point.untilSeq === null || entry.seq <= point.untilSeq) inRange = true;
  }
  // 選んだ時点の範囲に変更履歴が 1 回も無いか、範囲の中の回が消えている（削除した回の最大の `seq` が範囲の始まりより大きい）: 保持する回数を超えて消えた
  if (!inRange || (item.history_dropped_seq ?? 0) > point.fromSeq) {
    return { before: null, after: after.item, beforeBody: null, afterBody: after.body ?? body, trimmed: true, bodyUnavailable: false };
  }
  const bodyUnavailable = before.body === null || after.body === null;
  return {
    before: before.item,
    after: after.item,
    beforeBody: before.body,
    afterBody: after.body ?? body,
    trimmed: false,
    bodyUnavailable,
  };
};

/** jsdiff が返却した値（行の並びを `\n` でつないだもの）を、行の並びにする */
const splitLines = (value: string): string[] => {
  return (value.endsWith("\n") ? value.slice(0, -1) : value).split("\n");
};

/** 前後の文字列を行ごとに比べる。jsdiff が読み込めていないときと、打ち切ったときは null */
export const diffLineParts = ({ before, after, jsdiff }: { before: string; after: string; jsdiff: JsDiff }): LinePart[] | null => {
  const parts = jsdiff.diffLines(before, after, { timeout: LINE_DIFF_TIMEOUT_MS });
  // 時間内に終わらなかった
  if (parts === undefined) return null;
  return parts.map((part) => ({
    kind: part.added ? "added" : part.removed ? "removed" : "same",
    lines: splitLines(part.value),
  }));
};

/** HTML の本文の差分: 今の本文で追加した行と変えた行（今の本文の 1 始まりの行）と、削除しただけの箇所があるか */
type HtmlChangedLines = { added: number[]; changed: number[]; removedOnly: boolean };

/** 前後の HTML の原文を行ごとに比べ、追加した行・変えた行（削除した行と入れ替えた行）と、追加した行と隣り合わない削除した行があるかを返却する。差分を打ち切ったら null */
export const htmlChangedLines = ({ before, after, jsdiff }: { before: string; after: string; jsdiff: JsDiff }): HtmlChangedLines | null => {
  const parts = diffLineParts({ before, after, jsdiff });
  if (parts === null) return null;
  const added: number[] = [];
  const changed: number[] = [];
  let removedOnly = false;
  let nowLine = 0;
  parts.forEach((part, position) => {
    const neighbors = [parts[position - 1]?.kind, parts[position + 1]?.kind];
    if (part.kind === "removed") {
      // 追加した並びに隣らない削除した並びは、描いた結果にマーカーを付けられない
      if (!neighbors.includes("added")) removedOnly = true;
      return;
    }
    if (part.kind === "added") {
      // 削除した並びに隣る追加した並びは変えた行、それ以外は追加した行（空白だけの行は入れない）
      const target = neighbors.includes("removed") ? changed : added;
      part.lines.forEach((line, offset) => {
        if (line.trim() !== "") target.push(nowLine + offset + 1);
      });
    }
    nowLine += part.lines.length;
  });
  return { added, changed, removedOnly };
};

/** 行の差分のうち、削除した行のすぐ後に同じ行の数の追加した行が続くところを、変えた行の対にして返却する（`parts` の添え字の並び。前から 1 行ずつが対になる） */
export const pairedParts = (parts: LinePart[]): { removed: number; added: number }[] => {
  const pairs: { removed: number; added: number }[] = [];
  parts.forEach((part, position) => {
    const next = parts[position + 1];
    // 削除した行のすぐ後に、同じ行の数の追加した行が続く（間に変えない行を挟まない）
    if (part.kind === "removed" && next?.kind === "added" && next.lines.length === part.lines.length) {
      pairs.push({ removed: position, added: position + 1 });
    }
  });
  return pairs;
};

/** 単語の区切りに使用する分け方。ブラウザが `Intl.Segmenter` を持たなければ null（jsdiff の既定の区切りで比べる） */
let wordSegmenter: Intl.Segmenter | null | undefined;

/** 単語の区切りに使用する分け方を、最初に呼んだときに 1 つ作って再利用する */
const segmenterOf = (): Intl.Segmenter | null => {
  if (wordSegmenter === undefined) {
    wordSegmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter("ja", { granularity: "word" }) : null;
  }
  return wordSegmenter;
};

/** 部分の文字をつないだもの */
const joinText = (parts: InlinePart[]): string => {
  return parts.map((part) => part.text).join("");
};

/** 変えた行の対の前と今の文字を単語の単位で比べる。jsdiff を読み込めていない・時刻を過ぎた・打ち切った・同じ部分が少ない・部分をつないでも元の文字に戻らないときは null */
export const diffInline = ({ before, after, deadline, jsdiff }: { before: string; after: string; deadline: number; jsdiff: JsDiff }): InlineDiff | null => {
  const remaining = deadline - performance.now();
  if (remaining <= 0) return null;
  const segmenter = segmenterOf();
  const parts = jsdiff.diffWords(before, after, { timeout: remaining, ...(segmenter === null ? {} : { intlSegmenter: segmenter }) });
  // 時間内に終わらなかった
  if (parts === undefined) return null;
  const sameLength = parts.filter((part) => !part.added && !part.removed).reduce((total, part) => total + part.value.length, 0);
  const shorter = Math.min(before.length, after.length);
  // ほとんど書き換えた対には面を付けない
  if (shorter === 0 || sameLength / shorter < WORD_PAIR_MIN_SAME_RATIO) return null;
  const inline: InlineDiff = {
    before: parts.filter((part) => !part.added).map((part) => ({ kind: part.removed ? "removed" : "same", text: part.value })),
    after: parts.filter((part) => !part.removed).map((part) => ({ kind: part.added ? "added" : "same", text: part.value })),
  };
  // 同じ部分の文字が空白の違いで片側の文字とずれたとき、範囲を元の文字に適用できない
  if (joinText(inline.before) !== before || joinText(inline.after) !== after) return null;
  return inline;
};

/** 図の種類（記法の 1 行目の単語）→ 突き合わせの方式 */
type DiagramFlavor = "flowchart" | "sequence" | "class" | "er" | "state";

/** 図の種類（記法の 1 行目の単語）から、突き合わせの方式を決める。色を付けない種類は null */
const flavorOf = (type: string): DiagramFlavor | null => {
  if (!COLORED_DIAGRAM_TYPES.includes(type)) return null;
  const flavors: Record<string, DiagramFlavor> = {
    flowchart: "flowchart",
    graph: "flowchart",
    sequenceDiagram: "sequence",
    classDiagram: "class",
    erDiagram: "er",
    "stateDiagram-v2": "state",
  };
  return flavors[type] ?? null;
};

/** 図のノード 1 つ・辺 1 本の、突き合わせの材料。`name` は削除したものの一覧に出す名前（無ければ `text`） */
type DiagramPart = { key: string; text: string; name?: string; element: Element; box?: DOMRect | undefined };

/** 前のバージョンの材料。色を付ける要素は今のバージョンだけが持つ */
type PreviousPart = Pick<DiagramPart, "key" | "text" | "name">;

/** 図 1 枚のノードと辺 */
type DiagramParts<Part> = { nodes: Map<string, Part>; edges: Part[] };

/** 空白を 1 つにして前後を除く */
const normalized = (text: string | null | undefined): string => {
  return (text ?? "").replace(/\s+/g, " ").trim();
};

/** ノードの要素の id から「{描画の id}-」と末尾の「-{連番}」を除外したものを、ノードの鍵にする */
const nodeKey = ({ element, prefix }: { element: Element; prefix: string }): string => {
  const id = element.id.startsWith(`${prefix}-`) ? element.id.slice(prefix.length + 1) : element.id;
  return id.replace(/-\d+$/, "");
};

/** ノードの要素の、図の座標での矩形 */
const boxOf = (element: SVGGraphicsElement): DOMRect => {
  const box = element.getBBox();
  const matrix = element.transform.baseVal.consolidate()?.matrix;
  return new DOMRect(box.x + (matrix?.e ?? 0), box.y + (matrix?.f ?? 0), box.width, box.height);
};

/** 点に一番近い枠のノードの鍵 */
const nearestKey = ({ nodes, point }: { nodes: DiagramPart[]; point: DOMPoint }): string => {
  let best = "?";
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const node of nodes) {
    const box = node.box;
    if (box === undefined) continue;
    const dx = Math.max(box.x - point.x, 0, point.x - (box.x + box.width));
    const dy = Math.max(box.y - point.y, 0, point.y - (box.y + box.height));
    const distance = dx * dx + dy * dy;
    if (distance < bestDistance) {
      bestDistance = distance;
      best = node.key;
    }
  }
  return best;
};

/** 辺の `data-id` から端点の鍵を引く。端点はノードの鍵の一覧と突き合わせて決める（ノードの id に `_` を含んでも取り違えない） */
const edgeEnds = ({ dataId, nodeKeys }: { dataId: string; nodeKeys: Set<string> }): string => {
  const rest = dataId.replace(/^(L_|id_)/, "").replace(/_\d+$/, "").replace(/-\d+(?=_|$)/g, "");
  const cuts = [...rest.matchAll(/_/g)].map((found) => found.index ?? 0);
  const matched = cuts.find((cut) => nodeKeys.has(rest.slice(0, cut)) && nodeKeys.has(rest.slice(cut + 1)));
  const cut = matched ?? cuts[0];
  return cut === undefined ? rest : `${rest.slice(0, cut)}>${rest.slice(cut + 1)}`;
};

/** 1 枚の SVG から、ノードと辺の材料を取り出す。同じ端点の辺は出てきた順の番号で分ける */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
const extractDiagram = ({ root, flavor }: { root: SVGElement; flavor: DiagramFlavor }): DiagramParts<DiagramPart> => {
  const prefix = root.id;
  const nodeList: DiagramPart[] = [];
  const edges: { base: string; text: string; element: Element }[] = [];
  if (flavor === "sequence") {
    for (const participant of root.querySelectorAll('[data-et="participant"]')) {
      nodeList.push({ key: participant.getAttribute("data-id") ?? "", text: normalized(participant.textContent), element: participant });
    }
    // 参加者は上下 2 つ描かれる。生命線の x を、メッセージの端点の判定に使用する
    const lifelines = [...root.querySelectorAll('[data-et="life-line"]')].map((line) => ({
      key: line.getAttribute("data-id") ?? "",
      x: Number(line.getAttribute("x1")),
    }));
    const nearestLifeline = (x: number): string =>
      lifelines.reduce((best, line) => (Math.abs(line.x - x) < Math.abs(best.x - x) ? line : best), lifelines[0] ?? { key: "?", x }).key;
    const texts = [...root.querySelectorAll("text.messageText")];
    root.querySelectorAll<SVGGeometryElement>('[data-et="message"]').forEach((line, position) => {
      const length = line.getTotalLength();
      const label = texts[position];
      // 色を付けるのはメッセージの文字（線は文字の直後の兄弟）
      if (label === undefined) return;
      edges.push({
        base: `${nearestLifeline(line.getPointAtLength(0).x)}>${nearestLifeline(line.getPointAtLength(length).x)}`,
        text: normalized(label.textContent),
        element: label,
      });
    });
  } else {
    for (const node of root.querySelectorAll<SVGGraphicsElement>("g.node")) {
      // 枠は端点を座標で決める stateDiagram-v2 だけが使用する
      nodeList.push({ key: nodeKey({ element: node, prefix }), text: normalized(node.textContent), element: node, box: flavor === "state" ? boxOf(node) : undefined });
    }
    const nodeKeys = new Set(nodeList.map((node) => node.key));
    const labels = new Map<string, Element>();
    for (const label of root.querySelectorAll("g.label[data-id], g.edgeLabel [data-id]")) {
      labels.set(label.getAttribute("data-id") ?? "", label);
    }
    for (const path of root.querySelectorAll<SVGGeometryElement>('path[data-et="edge"]')) {
      const dataId = path.getAttribute("data-id") ?? "";
      const base =
        flavor === "state"
          ? // 遷移の id は並び順の番号だけのため、線の端の座標に一番近い状態を端点にする
            `${nearestKey({ nodes: nodeList, point: path.getPointAtLength(0) })}>${nearestKey({ nodes: nodeList, point: path.getPointAtLength(path.getTotalLength()) })}`
          : edgeEnds({ dataId, nodeKeys });
      edges.push({ base, text: normalized(labels.get(dataId)?.textContent), element: path });
    }
  }
  const counts = new Map<string, number>();
  const keyedEdges = edges.map((edge) => {
    const number = counts.get(edge.base) ?? 0;
    counts.set(edge.base, number + 1);
    return { key: `${edge.base}#${number}`, text: edge.text, element: edge.element };
  });
  // 参加者のように同じ鍵が複数あるノードは、先に出たものにまとめる
  const nodes = new Map<string, DiagramPart>();
  for (const node of nodeList) if (!nodes.has(node.key)) nodes.set(node.key, node);
  return { nodes, edges: keyedEdges };
};

/** 辺の鍵 `{元}>{先}#{番号}` を、削除したものの一覧に出す名前にする */
const edgeName = (edge: PreviousPart): string => {
  const name = edge.name ?? edge.text;
  return name !== "" ? name : edge.key.replace(/#\d+$/, "").replace(">", " → ");
};

/** 前後のバージョンで描いた SVG のノード・辺を鍵で突き合わせる。色を付けない種類と、突き合わせを打ち切ったときは null */
export const diffDiagram = ({ type, beforeSvg, afterSvg }: { type: string; beforeSvg: SVGElement; afterSvg: SVGElement }): DiagramDiff | null => {
  const flavor = flavorOf(type);
  if (flavor === null) return null;
  return compareDiagrams({ flavor, previous: extractDiagram({ root: beforeSvg, flavor }), current: extractDiagram({ root: afterSvg, flavor }) });
};

/** 前後のバージョンのノード・辺の材料を鍵で突き合わせて、追加した・変えた・削除したものに分ける。並びの突き合わせを打ち切ったときは null */
const compareDiagrams = ({
  flavor,
  previous,
  current,
}: {
  flavor: DiagramFlavor;
  previous: DiagramParts<PreviousPart>;
  current: DiagramParts<DiagramPart>;
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
}): DiagramDiff | null => {
  const result: DiagramDiff = { added: [], changed: [], removed: [] };
  for (const [key, node] of current.nodes) {
    const old = previous.nodes.get(key);
    if (old === undefined) result.added.push(node.element);
    else if (old.text !== node.text) result.changed.push(node.element);
  }
  for (const [key, node] of previous.nodes) {
    if (!current.nodes.has(key)) result.removed.push((node.name ?? node.text) !== "" ? (node.name ?? node.text) : key);
  }
  if (flavor === "sequence") {
    // メッセージは並び順で番号が振られるため、端点と文字の並びを行の差分と同じ要領で対応させる
    const signature = (edge: { key: string; text: string }): string => `${edge.key.replace(/#\d+$/, "")}:${edge.text}`;
    const parts = (getLibrary("jsdiff") as JsDiff).diffArrays(previous.edges.map(signature), current.edges.map(signature), { timeout: ARRAY_DIFF_TIMEOUT_MS });
    // 並びの突き合わせを打ち切った
    if (parts === undefined) return null;
    let nowPosition = 0;
    parts.forEach((part, position) => {
      if (part.added) {
        const removedBefore = parts[position - 1];
        part.value.forEach((_, offset) => {
          const edge = current.edges[nowPosition + offset];
          if (edge === undefined) return;
          const paired = removedBefore?.removed === true && (removedBefore.value[offset] ?? "").split(":")[0] === edge.key.replace(/#\d+$/, "");
          (paired ? result.changed : result.added).push(edge.element);
        });
        nowPosition += part.count ?? part.value.length;
      } else if (part.removed) {
        const addedAfter = parts[position + 1];
        part.value.forEach((signed, offset) => {
          const paired = addedAfter?.added === true && (addedAfter.value[offset] ?? "").split(":")[0] === signed.split(":")[0];
          if (!paired) result.removed.push(signed.slice(signed.indexOf(":") + 1) || signed);
        });
      } else {
        nowPosition += part.count ?? part.value.length;
      }
    });
    return result;
  }
  const previousEdges = new Map(previous.edges.map((edge) => [edge.key, edge]));
  const currentKeys = new Set(current.edges.map((edge) => edge.key));
  for (const edge of current.edges) {
    const old = previousEdges.get(edge.key);
    if (old === undefined) result.added.push(edge.element);
    else if (old.text !== edge.text) result.changed.push(edge.element);
  }
  for (const edge of previous.edges) if (!currentKeys.has(edge.key)) result.removed.push(edgeName(edge));
  return result;
};

/** 解析した flowchart の db のうち、図の差分に使用する構造（`mermaidAPI` は mermaid の型定義で `@internal` のため、使用する構造だけを書き込む） */
type ParsedFlowchart = {
  type: string;
  db: {
    getVertices: () => Map<string, { text?: string; labelType?: string }>;
    getEdges: () => { id: string; start: string; end: string; text?: string; labelType?: string }[];
  };
};

/** 解析した結果の種類（`Diagram.type`）のうち flowchart のもの */
const PARSED_FLOWCHART_TYPES: readonly string[] = ["flowchart-v2", "flowchart-elk"];

/** ラベルを画面に出る文字にそろえる（Markdown の記号と前後の `` ` ``・`<br>`・ほかのタグ・文字参照・`fa:fa-…` を除外する） */
const displayText = ({ text, labelType }: { text: string; labelType: string | undefined }): string => {
  let shown = text;
  if (labelType === "markdown") {
    shown = shown
      .replace(/^`|`$/g, "")
      .replace(/(\*\*|__)(.+?)\1/g, "$2")
      .replace(/\*(.+?)\*/g, "$1")
      .replace(/(?<!\w)_(.+?)_(?!\w)/g, "$1");
  }
  shown = shown.replace(/<br\s*\/?>/gi, " ").replace(/<[^>]*>/g, "");
  // 文字参照（`&amp;` など）を戻す
  const decoder = document.createElement("textarea");
  decoder.innerHTML = shown;
  return normalized(decoder.value.replace(/\bfa[bsrl]?:fa-[\w-]+/g, ""));
};

/** 解析した結果から取り出したノードと辺。辺は SVG の辺の `data-id` と同じ値の `id` を持つ */
type ParsedParts = { nodes: Map<string, PreviousPart>; edges: (PreviousPart & { id: string })[] };

/** 記法を mermaid で解析して、flowchart のノードと辺の鍵・文字（と削除したものに出す名前）を取り出す。flowchart でないときは null */
const parseFlowchart = async (source: string): Promise<ParsedParts | null> => {
  const parser = getLibrary("mermaid") as { mermaidAPI: { getDiagramFromText: (text: string) => Promise<ParsedFlowchart> } };
  const parsed = await parser.mermaidAPI.getDiagramFromText(source);
  if (!PARSED_FLOWCHART_TYPES.includes(parsed.type)) return null;
  const nodes = new Map<string, PreviousPart>();
  // SVG のノードの鍵は `flowchart-{id}`（`nodeKey` が描画の id と連番を除外した残り）
  for (const [id, vertex] of parsed.db.getVertices()) {
    const text = vertex.text ?? id;
    nodes.set(`flowchart-${id}`, { key: `flowchart-${id}`, text: normalized(text), name: displayText({ text, labelType: vertex.labelType }) });
  }
  const counts = new Map<string, number>();
  const edges = parsed.db.getEdges().map((edge) => {
    // 辺の鍵は `flowchart-` を付けない `{始点}>{終点}` に、同じ端点の中の並びの番号を付ける
    const base = `${edge.start}>${edge.end}`;
    const number = counts.get(base) ?? 0;
    counts.set(base, number + 1);
    const text = edge.text ?? "";
    return { id: edge.id, key: `${base}#${number}`, text: normalized(text), name: displayText({ text, labelType: edge.labelType }) };
  });
  return { nodes, edges };
};

/** flowchart の図の差分を、前のバージョンを SVG に描かず、前後の記法の解析で突き合わせる。flowchart でない種類と解析できなかったときは null */
export const diffDiagramFromSource = async ({ type, beforeSource, afterSource, afterSvg }: { type: string; beforeSource: string; afterSource: string; afterSvg: SVGElement }): Promise<DiagramDiff | null> => {
  if (flavorOf(type) !== "flowchart") return null;
  let previous: ParsedParts | null;
  let parsedNow: ParsedParts | null;
  try {
    previous = await parseFlowchart(beforeSource);
    parsedNow = await parseFlowchart(afterSource);
  } catch {
    // 解析できない記法（下書き）と、バージョンを上げて構造が変わった `mermaidAPI`: 前のバージョンを描いて突き合わせる側へ倒す
    return null;
  }
  if (previous === null || parsedNow === null) return null;
  // 色を付ける要素だけ今のバージョンの SVG から引き、文字は前後とも解析した結果で比べる
  const drawn = extractDiagram({ root: afterSvg, flavor: "flowchart" });
  const nodes = new Map<string, DiagramPart>();
  for (const [key, node] of drawn.nodes) nodes.set(key, { ...node, text: parsedNow.nodes.get(key)?.text ?? node.text });
  // 辺は SVG の `data-id` を解析した辺の `id` と突き合わせ、解析した辺の鍵で引く（`edgeEnds` で `data-id` を切ると、id に `_` を含むノードや id を付けた辺で前後の鍵がずれる）
  const parsedEdges = new Map(parsedNow.edges.map((edge) => [edge.id, edge]));
  const edges: DiagramPart[] = [];
  for (const edge of drawn.edges) {
    const parsedEdge = parsedEdges.get(edge.element.getAttribute("data-id") ?? "");
    // 解析した結果に無い辺: バージョンを上げて `data-id` の作り方が変わった
    if (parsedEdge === undefined) return null;
    edges.push({ ...edge, key: parsedEdge.key, text: parsedEdge.text });
  }
  return compareDiagrams({ flavor: "flowchart", previous, current: { nodes, edges } });
};

/** 本文の中の並びの順で対にした、選んだ時点と今の埋め込んだ HTML の範囲の中身 */
type EmbeddedHtmlPair = {
  /** 今の本文の中で何番目の範囲か（0 始まり。描いた本文の n 番目の `.mdmark-html` に該当する） */
  order: number;
  /** 選んだ時点の範囲の中身（`<!-- html -->` と `<!-- /html -->` の行を除いた行） */
  before: string;
  /** 今の範囲の中身（同上） */
  after: string;
};

/** 範囲のマーカーの行（1 始まり）の間にある行を、改行でつないだ文字列にする */
const embeddedHtmlContent = ({ lines, open, close }: { lines: string[]; open: number; close: number }): string => {
  return lines.slice(open, close - 1).join("\n");
};

/** 前後の Markdown の本文の埋め込んだ HTML の範囲を並びの順で対にし、中身が違う対だけを返却する。選んだ時点に対になる範囲が無い今の範囲は入れない */
export const pairEmbeddedHtml = ({ before, after }: { before: string; after: string }): EmbeddedHtmlPair[] => {
  const beforeLines = before.split("\n");
  const afterLines = after.split("\n");
  const beforeRanges = embeddedHtmlRanges(before);
  const pairs: EmbeddedHtmlPair[] = [];
  embeddedHtmlRanges(after).forEach((range, order) => {
    const previous = beforeRanges[order];
    if (previous === undefined) return;
    const pair = {
      order,
      before: embeddedHtmlContent({ lines: beforeLines, ...previous }),
      after: embeddedHtmlContent({ lines: afterLines, ...range }),
    };
    if (pair.before !== pair.after) pairs.push(pair);
  });
  return pairs;
};

/** 描いた前後の範囲の直下の要素（`outerHTML`）を並びで比べ、今の要素ごとに追加した・変わったのマーカーを返却する。変えていない要素は null。比べるのを打ち切ったら null */
// eslint-disable-next-line sonarjs/cognitive-complexity -- 分岐を 1 か所で読み込めるように保つ
export const childMarks = ({ before, after, jsdiff }: { before: string[]; after: string[]; jsdiff: JsDiff }): ("added" | "changed" | null)[] | null => {
  const parts = jsdiff.diffArrays(before, after, { timeout: ARRAY_DIFF_TIMEOUT_MS });
  // 打ち切り
  if (parts === undefined) return null;
  const marks: ("added" | "changed" | null)[] = [];
  // 直前の削除した並びのうち、追加した要素と対にできる残りの数
  let removedLeft = 0;
  for (const part of parts) {
    if (part.removed) {
      removedLeft = part.count ?? part.value.length;
    } else if (part.added) {
      // 削除した並びに続く追加した並びは、前から 1 つずつ削除した要素と対にして「変わった」、対にならない残りを「追加した」にする
      for (let position = 0; position < (part.count ?? part.value.length); position += 1) {
        marks.push(removedLeft > 0 ? "changed" : "added");
        removedLeft = Math.max(0, removedLeft - 1);
      }
    } else {
      removedLeft = 0;
      for (let position = 0; position < (part.count ?? part.value.length); position += 1) marks.push(null);
    }
  }
  return marks;
};

/** 時点の範囲で追加・変更・削除した項目を持つ種類（タブのマーカー）。差分を出していなければ空 */
export const changedKinds = (point: DiffPoint | null): Set<Kind> => {
  const kinds = new Set<Kind>();
  if (point === null) return kinds;
  for (const id of [...point.added, ...point.changed, ...point.removed.keys()]) {
    const kind = kindOfId(id);
    if (kind !== null) kinds.add(kind);
  }
  return kinds;
};

/** まとまりの ID の並びのうち、既読に無いものを並びの順で返却する */
export const unreadSetIds = ({ setIds, read }: { setIds: readonly string[]; read: readonly string[] }): string[] => {
  const known = new Set(read);
  return setIds.filter((id) => !known.has(id));
};

/** 未読のまとまりで追加・変更された項目の ID を返却する（その範囲で削除した項目は除く）。一覧の「変更」の条件に使用する */
export const unreadChangedIds = ({ changes, unread }: { changes: Changes; unread: readonly string[] }): Set<string> => {
  const groups = changes.sets.filter((set) => unread.includes(set.id));
  const point = buildPoint({ sel: "", name: "", sub: "", groups, fromSeq: 0, untilSeq: null });
  return new Set([...point.added, ...point.changed]);
};
