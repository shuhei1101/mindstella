// 設定の画面の「MindStella のセッション」の区画へ指定する、使用中のアカウントと切り替えの再起動の依頼
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { AccountRestartRequest } from "@/features/settings/workspace-settings/components/session-account-field";
import { apiClient } from "@/shared/adapters/api-client";
import { getGetSessionQueryOptions, getPostSessionRestartUrl } from "@/shared/api/generated/preview";
import { AppError } from "@/shared/core/app-error";
import { SESSION_QUERY_KEY } from "@/shared/hooks/use-session-status";

/** 画面の MindStella のセッションの状態のうち、アカウントの項目 */
type SessionAccountReply = { status: string; account?: string | null; specified_account?: string | null; last_error?: string | null };

/** 切り替え先のアカウントを借りられずに前のアカウントで起動し直したときの `last_error` の接頭辞 */
const SWITCH_FAILURE_PREFIX = "account_switch: ";

export const useSessionAccount = () => {
  const queryClient = useQueryClient();
  const query = useQuery({
    ...getGetSessionQueryOptions(),
    queryKey: SESSION_QUERY_KEY,
    select: (response) => (response.status === 200 ? (response.data as unknown as SessionAccountReply) : null),
  });
  const restart = useMutation({
    mutationFn: (request: AccountRestartRequest) =>
      apiClient(getPostSessionRestartUrl(), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request) }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY }),
  });
  const data = query.data ?? null;
  const account = data === null || data.status === "none" ? null : (data.account ?? null);
  return {
    account,
    specified: data?.specified_account !== undefined && data.specified_account !== null,
    restarting: restart.isPending || data?.status === "restarting",
    error: restart.error instanceof AppError ? restart.error.message : null,
    switchFailure: data?.last_error?.startsWith(SWITCH_FAILURE_PREFIX) === true ? data.last_error.slice(SWITCH_FAILURE_PREFIX.length) : null,
    onRestart: (request: AccountRestartRequest, onAccepted: () => void) => { restart.mutate(request, { onSuccess: onAccepted }); },
    onClearError: () => { restart.reset(); },
  };
};
