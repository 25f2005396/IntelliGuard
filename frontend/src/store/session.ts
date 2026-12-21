import { create } from "zustand";

/** The access token lives in memory only, so it is gone when the tab closes. */
type SessionState = {
  accessToken: string | null;
  setAccessToken: (token: string | null) => void;
};

export const useSession = create<SessionState>((set) => ({
  accessToken: null,
  setAccessToken: (accessToken) => set({ accessToken }),
}));
