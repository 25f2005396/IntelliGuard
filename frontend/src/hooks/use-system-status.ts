import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { SystemStatus } from "@/types/api";

export const useSystemStatus = (enabled: boolean) =>
  useQuery({
    queryKey: ["system-status"],
    queryFn: () => api<SystemStatus>("/system/status"),
    refetchInterval: 5000,
    enabled,
  });
