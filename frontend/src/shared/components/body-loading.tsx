// 描画のライブラリを待つ間に、本文の位置へ出す読み込み中の表示。待ちが長いときは文言を替える
import { Loader } from "@mantine/core";

import classes from "./body-loading.module.css";

const LABEL_LOADING = "本文を読み込んでいます";
const LABEL_SLOW = "本文の読み込みに時間がかかっています";

type BodyLoadingProps = {
  /** 待ちが長いか。真のときは、時間がかかっていることを伝える文言に替える */
  slow?: boolean;
  /** 待ちが長くなるまで文言を出さず、回るアイコンのみを出すか（モックで比べる案） */
  iconOnly?: boolean;
};

export const BodyLoading = ({ slow = false, iconOnly = false }: BodyLoadingProps) => {
  const label = slow ? LABEL_SLOW : LABEL_LOADING;
  const labelled = !iconOnly || slow;
  return (
    <p role="status" data-body-loading className={classes.root} {...(labelled ? {} : { "aria-label": label })}>
      <Loader size="xs" aria-hidden className={classes.loader} />
      {labelled ? label : null}
    </p>
  );
};
