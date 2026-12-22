import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Dataset, Experiment, Page } from "@/types/api";

export const useDatasets = () =>
  useQuery({
    queryKey: ["datasets"],
    queryFn: () => api<Dataset[]>("/datasets"),
    refetchInterval: ({ state }) => (state.data?.some((d) => d.status === "checking") ? 1000 : false),
  });

export const useExperiments = (query: Record<string, string | number | undefined>) =>
  useQuery({
    queryKey: ["experiments", query],
    queryFn: () => api<Page<Experiment>>("/experiments", { query }),
    placeholderData: keepPreviousData,
    refetchInterval: ({ state }) => (state.data?.items.some((e) => e.status === "queued" || e.status === "running") ? 1500 : false),
  });
