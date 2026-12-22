import { useQuery } from "@tanstack/react-query";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import type { AlertSummary } from "@/types/api";

/** What nobody has acknowledged yet. Pushed messages refresh it, and so does every reconnection. */
export function useAlertSummary() {
  const { can } = useMe();
  return useQuery({
    queryKey: ["alerts", "summary"],
    queryFn: () => api<AlertSummary>("/alerts/summary"),
    enabled: can("incidents.view"),
    refetchInterval: 60_000,
  });
}
