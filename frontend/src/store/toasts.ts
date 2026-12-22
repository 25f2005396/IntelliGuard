import { create } from "zustand";
import type { Tone } from "@/components/ui/display";

type Toast = { id: number; message: string; tone: Tone; href?: string };
type ToastState = {
  toasts: Toast[];
  show: (message: string, tone?: Tone, href?: string) => void;
  dismiss: (id: number) => void;
};

let nextId = 1;

export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  show: (message, tone = "ok", href) => {
    const id = nextId++;
    set((s) => ({ toasts: [...s.toasts.slice(-2), { id, message, tone, href }] }));
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), href ? 12_000 : 6000);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));
