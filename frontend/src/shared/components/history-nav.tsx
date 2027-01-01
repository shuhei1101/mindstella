// 詳細の履歴を戻る・進むボタンの組（詳細パネル・詳細の全画面・CLAUDE.md のペインの見出しに配置する）
import { ReasonButton } from "@/shared/components/reason-button";

export type HistoryNavProps = {
  /** 履歴の前に項目があるか。無い間は理由を出して押せなくする */
  canBack: boolean;
  /** 履歴の次に項目があるか。無い間は理由を出して押せなくする */
  canForward: boolean;
  onBack: () => void;
  onForward: () => void;
};

/** 見出しのボタンの並びの間隔をそのまま適用するため、2 つのボタンを囲む要素を持たない */
export const HistoryNav = ({ canBack, canForward, onBack, onForward }: HistoryNavProps) => (
  <>
    <ReasonButton label="前の項目へ戻る" reason={canBack ? null : "前の項目はありません"} onPress={onBack}>
      ←
    </ReasonButton>
    <ReasonButton label="次の項目へ進む" reason={canForward ? null : "次の項目はありません"} onPress={onForward}>
      →
    </ReasonButton>
  </>
);
