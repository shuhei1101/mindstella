// 絶対パスの全文。フォルダの区切りで折り返し、区切りの間が長い場合は途中でも折り返す
import { Fragment } from "react";

import { splitPath } from "@/shared/core/claude-md";

import classes from "./path-text.module.css";

type PathTextProps = {
  path: string;
  /** ファイル名を太字にして、フォルダと見分けやすくするか */
  emphasizeName?: boolean;
};

export const PathText = ({ path, emphasizeName = false }: PathTextProps) => {
  const { folder, name } = splitPath(path);
  return (
    <span className={classes.path}>
      {folder.split("/").slice(0, -1).map((part, at) => (
        // 同じ名前のフォルダが並ぶため、階層の位置を key にする
        <Fragment key={at}>
          {`${part}/`}
          <wbr />
        </Fragment>
      ))}
      <span data-emphasized={emphasizeName || undefined} className={classes.name}>{name}</span>
    </span>
  );
};
