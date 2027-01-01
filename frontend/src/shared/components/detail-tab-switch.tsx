// 詳細の見出しに出す、本文・関連・コメントのアイコンのみの切り替え（詳細パネル・詳細の全画面・CLAUDE.md のペインの見出しに配置する）
import { ActionIcon } from "@mantine/core";

import { Icon, type IconName } from "@/shared/components/icon";
import type { DetailTab } from "@/shared/stores/prefs-store";
import pressedStyles from "@/shared/styles/pressed-icon.module.css";

import classes from "./detail-tab-switch.module.css";

export type DetailTabSwitchProps = {
  tab: DetailTab;
  onTab: (tab: DetailTab) => void;
  /** コメントのタブを出すか（配る書き出しでは出さない） */
  comments: boolean;
  /** コメントのタブの件数。0 のときはバッジを描かない */
  commentCount: number;
  /** 出すタブ。省くと本文・関連・コメントの全て */
  keys?: readonly DetailTab[];
};

/** 件数のバッジの文字の上限（超えたら `99+`） */
const COUNT_CAP = 99;

const TAB_BUTTONS: { key: DetailTab; label: string; icon: IconName }[] = [
  { key: "main", label: "本文", icon: "doc" },
  { key: "related", label: "関連", icon: "chain" },
  { key: "comments", label: "コメント", icon: "comment" },
];

/** 今のタブのボタンを押した状態にする */
export const DetailTabSwitch = ({ tab, onTab, comments, commentCount, keys }: DetailTabSwitchProps) => (
  <div role="group" aria-label="詳細の表示" className={classes.tabs}>
    {TAB_BUTTONS.filter((entry) => (entry.key !== "comments" || comments) && (keys === undefined || keys.includes(entry.key))).map((entry) => {
      const count = entry.key === "comments" ? commentCount : 0;
      const label = count > 0 ? `${entry.label}（${String(count)} 件）` : entry.label;
      return (
        <ActionIcon key={entry.key} variant="subtle" className={`${pressedStyles.pressedIcon} ${classes.tab}`} aria-pressed={entry.key === tab} aria-label={label} data-tooltip={entry.label} onClick={() => { onTab(entry.key); }}>
          <Icon name={entry.icon} />
          {count > 0 ? (
            // 横にスクロールする並びの中で切れないよう、バッジはボタンの内側の右上に重ねる
            <span aria-hidden="true" className={classes.count}>
              {count > COUNT_CAP ? `${String(COUNT_CAP)}+` : count}
            </span>
          ) : null}
        </ActionIcon>
      );
    })}
  </div>
);
