import { create } from "zustand";
import { persist } from "zustand/middleware";

type Overlays = { boxes: boolean; paths: boolean; zones: boolean; skeletons: boolean };

/** What is drawn over live video. Remembered in this browser. */
export const useOverlay = create<Overlays & { toggle: (key: keyof Overlays) => void }>()(
  persist(
    (set) => ({
      boxes: true,
      paths: false,
      zones: true,
      skeletons: true,
      toggle: (key) => set((s) => ({ [key]: !s[key] })),
    }),
    { name: "overlay" },
  ),
);
