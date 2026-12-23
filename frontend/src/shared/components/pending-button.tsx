// 書き込みの応答を待つ間の表示を持つ Mantine の Button。待つ間は押せなくし、1 秒を超えたら中身を残したまま回るマーカーを重ねる
import { Button, type ButtonProps } from "@mantine/core";
import { useEffect, useState, type ComponentPropsWithoutRef, type Ref } from "react";

/** 待つ間に回るマーカーを出すまでのミリ秒（1 秒未満の待ちでは出さない） */
export const PENDING_SPINNER_DELAY_MS = 1000;

type PendingButtonProps = ButtonProps &
  Omit<ComponentPropsWithoutRef<"button">, keyof ButtonProps> & {
    /** 書き込みの応答を待つ間か。真の間は押せなくし、1 秒を超えたら `loading` にする（中身は残すので幅とボタンの名前を変えない） */
    pending: boolean;
    ref?: Ref<HTMLButtonElement>;
  };

/** `pending` が真になってから 1 秒を超えたかを返却する */
const useSpinnerShown = (pending: boolean): boolean => {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!pending) return undefined;
    const timer = window.setTimeout(() => { setShown(true); }, PENDING_SPINNER_DELAY_MS);
    // 待つ間が終わったら、次に待つときに 1 秒を数え直す
    return () => {
      window.clearTimeout(timer);
      setShown(false);
    };
  }, [pending]);
  return pending && shown;
};

export const PendingButton = ({ pending, disabled, ...props }: PendingButtonProps) => {
  const spinner = useSpinnerShown(pending);
  return <Button type="button" {...props} disabled={pending || disabled === true} aria-busy={pending || undefined} loading={spinner} />;
};
