// Web フォントが適用されたことの通知。後から適用されると文字の幅と行数が変わるため、大きさ・位置を測る処理が合わせ直しに使用する

/** 書体が適用された後に呼ぶ処理 */
export type OnFontsApplied = () => void;

/** 監視を終える関数 */
export type StopWatchingFonts = () => void;

// 書体の数（数百件）× 監視する処理の数の通知を作らないよう、書体の監視を文書で 1 つにまとめる
const listeners = new Set<OnFontsApplied>();
const watched = new WeakSet<FontFace>();
let started = false;
let queued = false;

/** 次の描画の前に、監視している処理を 1 回ずつ呼ぶ */
const notify = (): void => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    for (const listener of [...listeners]) listener();
  });
};

/** まだ監視していない書体の完了を待つ。取得に失敗した書体は表示が変わらないため、何もしない */
const watchNewFaces = (): void => {
  document.fonts.forEach((face) => {
    if (watched.has(face)) return;
    watched.add(face);
    face.loaded.then(notify, () => undefined);
  });
};

/** 書体のファイルが適用されるたびに `onApplied` を呼ぶ。同じ描画までに適用された分は 1 回にまとめ、取得に失敗した書体では呼ばない */
export const watchFonts = (onApplied: OnFontsApplied): StopWatchingFonts => {
  if (!started) {
    started = true;
    // 今の時点で適用済みの書体は、呼び出し側が測る時点の表示に反映されているため通知しない
    document.fonts.forEach((face) => { if (face.status === "loaded") watched.add(face); });
    watchNewFaces();
    // CSS が届くと書体が増える。link 要素の load は文書まで伝わらないため、捕捉の段階で受ける
    document.addEventListener("load", (event) => {
      // 適用は link 要素の onload で行われるため、適用された後の描画の前に一覧を取得する
      if (event.target instanceof HTMLLinkElement) requestAnimationFrame(watchNewFaces);
    }, true);
  }
  listeners.add(onApplied);
  return () => { listeners.delete(onApplied); };
};
