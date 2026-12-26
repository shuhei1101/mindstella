// 左のパネルか絞り込みのドロワーを開いている間に、操作できなくする（`inert` にする）画面の区画を求める

/** 開いているパネルとドロワー */
export type InertScopeInput = {
  /** 左右のパネルが窓いっぱいに出る幅（900px 以下）か */
  narrow: boolean;
  /** 左のパネル（無い・開いている・コメントの一覧をピン止めして開いている） */
  left: "none" | "open" | "pinned";
  /** 絞り込みのドロワーを描いているか */
  drawer: boolean;
  /** 右のパネル（詳細パネル・項目の追加の入力・ワークスペースルールのペイン）を開いているか */
  right: boolean;
  /** 右のパネルを左のパネルより前に出しているか */
  raised: boolean;
};

/** 区画ごとの、`inert` にするか */
export type InertScope = {
  /** トップバーとタブのバー */
  topbar: boolean;
  /** 本文。ドロワーは本文の中にあるため、ドロワーを開いている間は偽にする */
  screen: boolean;
  right: boolean;
  left: boolean;
};

export const inertScopeOf = ({ narrow, left, drawer, right, raised }: InertScopeInput): InertScope => {
  // ピン止めしたコメントの一覧は、窓いっぱいに出る幅でのみ後ろを覆う
  const covering = left === "open" || (left === "pinned" && narrow);
  return {
    topbar: narrow && (covering || (drawer && right)),
    screen: covering,
    right: drawer || (covering && !raised),
    left: narrow && raised,
  };
};
