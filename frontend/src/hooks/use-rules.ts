import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Boundary, Schedule, Zone } from "@/types/api";

export const useSchedules = () => useQuery({ queryKey: ["rules", "schedules"], queryFn: () => api<Schedule[]>("/schedules") });

/** Zones and boundaries of all cameras. */
export const useRules = (enabled = true) =>
  useQuery({
    queryKey: ["rules", "shapes"],
    queryFn: async () => {
      const [zones, boundaries] = await Promise.all([api<Zone[]>("/zones"), api<Boundary[]>("/boundaries")]);
      return { zones, boundaries };
    },
    enabled,
  });
