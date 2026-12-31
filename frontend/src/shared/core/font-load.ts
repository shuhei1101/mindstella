// Web フォントが適用されたことの通知。後から適用されると文字の幅と行数が変わるため、大きさ・位置を測る処理が合わせ直しに使用する

/** 書体が適用された後に呼ぶ処理 */
export type OnFontsApplied = () => void;

/** 監視を終える関数 */
export type StopWatchingFonts = () => void;

/** 書体のファイルが適用されるたびに `onApplied` を呼ぶ。同じ描画までに適用された分は 1 回にまとめ、取得に失敗した書体では呼ばない */
export const watchFonts = (onApplied: OnFontsApplied): StopWatchingFonts => {
  void onApplied;
  throw new Error("Not implemented");
};
