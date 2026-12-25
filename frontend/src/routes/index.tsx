// SPA のルート（/）。search を検証し、記録に合わない値は画面が除外する
import { createFileRoute } from "@tanstack/react-router";

import { PreviewShell } from "@/app/preview-shell";
import { parsePreviewSearch } from "@/shared/core/preview-search";
import { prefetchPreview } from "@/shared/hooks/preview-queries";

export const Route = createFileRoute("/")({
  validateSearch: parsePreviewSearch,
  loader: ({ context: { queryClient } }) => prefetchPreview(queryClient),
  component: PreviewShell,
});
