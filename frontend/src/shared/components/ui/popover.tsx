// shadcn/ui の Popover（Base UI バージョン）
import { Popover as BasePopover } from "@base-ui/react/popover";
import type { ComponentProps } from "react";

import { cn } from "@/shared/lib/cn";

export const Popover = BasePopover.Root;
export const PopoverTrigger = BasePopover.Trigger;
export const PopoverTitle = BasePopover.Title;

export const PopoverContent = ({
  className,
  align,
  ...props
}: Omit<ComponentProps<typeof BasePopover.Popup>, "className"> & {
  className?: string;
  align?: ComponentProps<typeof BasePopover.Positioner>["align"];
}) => (
  <BasePopover.Portal>
    <BasePopover.Positioner sideOffset={6} align={align} className="z-50">
      <BasePopover.Popup className={cn("rounded-card border border-border bg-popover p-2 text-popover-foreground shadow-lg", className)} {...props} />
    </BasePopover.Positioner>
  </BasePopover.Portal>
);
