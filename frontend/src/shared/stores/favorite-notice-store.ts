// お気に入りを変更できなかったときに画面の下に出す知らせ
import { create } from "zustand";

/** 画面の下の知らせ */
export type FavoriteNotice = { text: string; at: number };

const useFavoriteNoticeStore = create<{ notice: FavoriteNotice | null }>()(() => ({ notice: null }));

/** 知らせを「お気に入りを変更できませんでした。{detail}」にし、出した日時を控える（前の知らせは置き換える） */
export const showFavoriteFailure = (detail: string): void => {
  useFavoriteNoticeStore.setState({ notice: { text: `お気に入りを変更できませんでした。${detail}`, at: Date.now() } });
};

/** 出している知らせ。出していなければ null */
export const useFavoriteNotice = (): FavoriteNotice | null => useFavoriteNoticeStore((state) => state.notice);

/** 知らせを消す（外枠が 6 秒後に呼ぶ） */
export const clearFavoriteNotice = (): void => {
  useFavoriteNoticeStore.setState({ notice: null });
};
