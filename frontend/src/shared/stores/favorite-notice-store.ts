// お気に入りを変更できなかったときに画面の下に出す通知し
import { create } from "zustand";

/** 画面の下の通知し */
export type FavoriteNotice = { text: string; at: number };

const useFavoriteNoticeStore = create<{ notice: FavoriteNotice | null }>()(() => ({ notice: null }));

/** 通知を「お気に入りを変更できませんでした。{detail}」にし、出した日時を記録する（前の通知は置き換える） */
export const showFavoriteFailure = (detail: string): void => {
  useFavoriteNoticeStore.setState({ notice: { text: `お気に入りを変更できませんでした。${detail}`, at: Date.now() } });
};

/** 出している通知し。出していなければ null */
export const useFavoriteNotice = (): FavoriteNotice | null => useFavoriteNoticeStore((state) => state.notice);

/** 通知を削除する（外枠が 6 秒後に呼ぶ） */
export const clearFavoriteNotice = (): void => {
  useFavoriteNoticeStore.setState({ notice: null });
};
