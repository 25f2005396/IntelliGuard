import { create } from "zustand";
import { persist } from "zustand/middleware";

/** What is drawn over live video. Remembered in this browser. */
export const useOverlay = create<{ boxes: boolean; paths: boolean; toggle: (key: "boxes" | "paths") => void }>()(
  persist(
    (set) => ({
      boxes: true,
      paths: false,
      toggle: (key) => set((s) => ({ [key]: !s[key] })),
    }),
    { name: "overlay" },
  ),
);
