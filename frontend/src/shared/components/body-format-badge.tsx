// 本文の形式の札（部品設計『本文の形式の札.tsx』）。色だけに頼らず、`MD` / `HTML` の文字で伝える
import { OutlineBadge } from "@/shared/components/outline-badge";

import classes from "./body-format-badge.module.css";

const FORMAT_LABEL = { md: "MD", html: "HTML" } as const;
const FORMAT_TITLE = { md: "本文は Markdown", html: "本文は HTML" } as const;

type BodyFormatBadgeProps = { format: "md" | "html" };

export const BodyFormatBadge = ({ format }: BodyFormatBadgeProps) => (
  <OutlineBadge label={FORMAT_LABEL[format]} title={FORMAT_TITLE[format]} className={classes.badge} dataAttributes={{ "data-format": format }} />
);
