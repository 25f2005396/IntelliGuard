import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { Alert } from "@/types/api";

/** Whether this browser shows system notifications. Every browser asks for permission by itself. */
export const useNotify = create<{ enabled: boolean; setEnabled: (enabled: boolean) => void }>()(
  persist((set) => ({ enabled: false, setEnabled: (enabled) => set({ enabled }) }), { name: "notify" }),
);

export function showNotification(alert: Alert, open: () => void) {
  if (!useNotify.getState().enabled || !("Notification" in window) || Notification.permission !== "granted") return;
  // The same tag from several open tabs shows only one notification.
  const notification = new Notification(`${alert.title}, ${alert.camera_name}`, { body: alert.message, tag: alert.id });
  notification.onclick = () => {
    window.focus();
    open();
  };
}
