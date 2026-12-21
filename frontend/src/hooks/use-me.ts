import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Me } from "@/types/api";

export const useMeQuery = () =>
  useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me"), staleTime: 60_000 });

/** For pages inside the signed-in layout, which renders only once this has loaded. */
export function useMe() {
  const { data } = useMeQuery();
  if (!data) throw new Error("useMe was called outside the signed-in layout");
  return { ...data, can: (permission: string) => data.permissions.includes(permission) };
}
