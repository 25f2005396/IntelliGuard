import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Heatmap, HistoryPoint, Overview } from "@/types/api";

/** Refreshed by the live connection. The interval covers the change of hour and day. */
export const useOverview = (enabled: boolean) =>
  useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/analytics/overview"), refetchInterval: 60_000, enabled });

export const useHistory = (hours: number) =>
  useQuery({
    queryKey: ["system-history", hours],
    queryFn: () => api<HistoryPoint[]>("/system/history", { query: { hours } }),
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });

export const useDayHeatmap = (cameraId: string) =>
  useQuery({
    queryKey: ["heatmap", cameraId, "last-day"],
    queryFn: () => {
      const now = Date.now();
      return api<Heatmap>("/analytics/heatmaps", { query: { camera_id: cameraId, subject: "person", since: new Date(now - 86_400_000).toISOString(), until: new Date(now).toISOString() } });
    },
    placeholderData: keepPreviousData,
    refetchInterval: 300_000,
  });
