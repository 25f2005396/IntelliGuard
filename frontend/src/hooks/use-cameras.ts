import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Camera, CameraGroup, Page } from "@/types/api";

/** Up to 100 cameras, for the live wall and the command center. */
export const useAllCameras = (enabled = true) =>
  useQuery({
    queryKey: ["cameras", "all"],
    queryFn: () => api<Page<Camera>>("/cameras", { query: { page_size: 100 } }),
    enabled,
  });

export const useCameraGroups = () =>
  useQuery({ queryKey: ["cameras", "groups"], queryFn: () => api<CameraGroup[]>("/camera-groups") });
