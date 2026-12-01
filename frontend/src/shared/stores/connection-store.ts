// 書き換えの通知がつながっているか（インターフェース定義『SPAを開く』の制約「接続の状態」）
import { create } from "zustand";

export type Connection = "online" | "offline";

type ConnectionState = {
  /** トップバーの `connection` に引き渡す */
  connection: Connection;
  /** 更新のボタンで再接続している間か。トップバーの `refreshing` に引き渡す */
  refreshing: boolean;
  /** 接続の状態を書き換える */
  setConnection: (connection: Connection) => void;
  /** 再接続している間かを書き換える */
  setRefreshing: (refreshing: boolean) => void;
};

export const useConnectionStore = create<ConnectionState>()((set) => ({
  connection: "online",
  refreshing: false,
  setConnection: (connection) => {
    set({ connection });
  },
  setRefreshing: (refreshing) => {
    set({ refreshing });
  },
}));
