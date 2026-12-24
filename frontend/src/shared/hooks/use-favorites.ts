// ワークスペースのお気に入りと、その並び・絞り込みの端末の上書きを読み込み、登録・解除する
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { postFavorites, type getRecordsResponse } from "@/shared/api/generated/preview";
import { AppError } from "@/shared/core/app-error";
import { isEmbedded } from "@/shared/core/embedded";
import { legacyFavoritesToSend, toggleFavorite } from "@/shared/core/favorites";
import { buildIndex, type MindmapData } from "@/shared/core/records";
import { recordsQuery } from "@/shared/hooks/preview-queries";
import { showFavoriteFailure } from "@/shared/stores/favorite-notice-store";
import { readPrefs, usePrefs, writePrefs } from "@/shared/stores/prefs-store";

type Favorites = {
  /** お気に入りに登録した項目の ID */
  ids: ReadonlySet<string>;
  /** カードの一覧でお気に入りを先頭に並べるか */
  first: boolean;
  /** お気に入りの項目だけを表示するか */
  only: boolean;
  /** 星を押せないか（配る書き出し） */
  disabled: boolean;
  /** 項目をお気に入りに登録・解除する */
  toggle: (id: string) => void;
  /** 「お気に入りだけを表示する」の上書きを削除する */
  clearOnly: () => void;
};

const NO_FAVORITES: readonly string[] = [];

/** 記録の query の応答から記録を取り出す（読み込めていなければ null） */
const recordsOf = (response: getRecordsResponse | undefined): MindmapData | null =>
  response?.status === 200 ? (response.data as unknown as MindmapData) : null;

/** 記録の query の `favorites` を書き換える（記録を読み込めていなければ何もしない） */
const setCachedFavorites = ({ queryClient, favorites }: { queryClient: QueryClient; favorites: readonly string[] }): void => {
  queryClient.setQueryData<getRecordsResponse>(recordsQuery().queryKey, (response) => {
    const data = recordsOf(response);
    if (response === undefined || data === null) return response;
    return { ...response, data: { ...data, favorites: [...favorites] } } as unknown as getRecordsResponse;
  });
};

/** 失敗の理由（`AppError` なら応答の `detail`） */
const detailOf = (error: unknown): string => (error instanceof AppError || error instanceof Error ? error.message : String(error));

export const useFavorites = (): Favorites => {
  const prefs = usePrefs();
  const queryClient = useQueryClient();
  const records = useQuery(recordsQuery());
  const favorites = recordsOf(records.data)?.favorites ?? NO_FAVORITES;
  const disabled = isEmbedded();
  const mutation = useMutation({
    mutationFn: async ({ id, favorite }: { id: string; favorite: boolean; previous: readonly string[] }) => postFavorites({ id, favorite }),
    onSuccess: (response) => {
      // 200 の応答の並びで描き直す
      if (response.status === 200) setCachedFavorites({ queryClient, favorites: response.data.favorites });
    },
    onError: (error, { previous }) => {
      // 押す前の状態に戻し、画面の下に通知する
      setCachedFavorites({ queryClient, favorites: previous });
      showFavoriteFailure(detailOf(error));
    },
  });
  /** 押した時点で星を切り替えてから送信する */
  const send = (id: string): void => {
    // 再読み込みで押した後の値が上書きされないよう、進行中の記録の取得を止めてから切り替える
    void queryClient.cancelQueries({ queryKey: recordsQuery().queryKey });
    const previous = recordsOf(queryClient.getQueryData<getRecordsResponse>(recordsQuery().queryKey))?.favorites ?? NO_FAVORITES;
    setCachedFavorites({ queryClient, favorites: toggleFavorite({ favorites: previous, id }) });
    mutation.mutate({ id, favorite: !previous.includes(id), previous });
  };
  return {
    ids: new Set(favorites),
    first: prefs.favoritesFirst !== false,
    only: prefs.favoritesOnly === true,
    disabled,
    toggle: (id) => {
      // 配る書き出しでは押せない
      if (disabled) return;
      send(id);
    },
    clearOnly: () => {
      writePrefs({ favoritesOnly: null });
    },
  };
};

/** 端末に残った前のバージョンのお気に入りのうち記録にある ID を 1 件ずつ登録し、全て 200 なら true */
const sendLegacy = async (ids: readonly string[]): Promise<boolean> => {
  for (const id of ids) {
    const response = await postFavorites({ id, favorite: true }).catch(() => null);
    // 1 件でも 200 でなければそこで止める
    if (response?.status !== 200) return false;
  }
  return true;
};

/** 端末に残った前のバージョンのお気に入りを、記録を読み込んだ後に 1 度だけワークスペースのお気に入りへ移す */
export const useLegacyFavoritesMigration = (): void => {
  const queryClient = useQueryClient();
  const records = useQuery(recordsQuery());
  const data = recordsOf(records.data);
  const started = useRef(false);
  // 端末の保存領域（React の外）とサーバーを、記録を読み込んだ時点で 1 度だけ同期する
  useEffect(() => {
    // 記録を読み込んでいない・配る書き出し・実行済みのときは移さない
    if (data === null || isEmbedded() || started.current) return;
    started.current = true;
    const legacy = readPrefs().favorites;
    if (legacy === undefined || legacy === null) return;
    const known = new Set(buildIndex(data).byId.keys());
    const ids = legacyFavoritesToSend({ legacy, known, current: new Set(data.favorites ?? []) });
    void sendLegacy(ids).then(async (done) => {
      // 失敗は画面に出さず、端末の値を残して次に開いたときに移し直す
      if (!done) return;
      writePrefs({ favorites: undefined });
      await queryClient.invalidateQueries({ queryKey: recordsQuery().queryKey });
    });
  }, [data, queryClient]);
};
