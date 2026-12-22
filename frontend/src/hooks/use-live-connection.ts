import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { freshToken } from "@/lib/api";
import { deliverTracks, onWatchedChange, watchedCameras } from "@/lib/tracks";
import { useLive } from "@/store/live";

/** Keeps one WebSocket open while signed in and reconnects when it drops. */
export function useLiveConnection(enabled: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    const { replace, update, setDetector, interrupt, reset } = useLive.getState();
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let delay = 1000;
    let left = false;

    const watch = (cameraIds: string[]) => {
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ watch: cameraIds }));
    };
    onWatchedChange(watch);

    const retry = () => {
      if (left) return;
      interrupt();
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 15_000);
    };

    async function connect() {
      let token: string;
      try {
        token = await freshToken();
      } catch {
        return retry();
      }
      if (left) return;
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/ws`);
      socket.onopen = () => {
        socket?.send(JSON.stringify({ token }));
        watch(watchedCameras());
      };
      socket.onclose = retry;
      socket.onmessage = ({ data }) => {
        const message = JSON.parse(data);
        if (message.channel === "camera.tracks") return deliverTracks(message.data);
        if (message.channel === "detector.status") return setDetector(message.data);
        if (message.channel !== "camera.status") return;
        if (message.type === "snapshot") {
          delay = 1000;
          replace(message.data);
          // Anything may have changed while there was no connection.
          client.invalidateQueries({ queryKey: ["cameras"] });
          return;
        }
        const before = useLive.getState().cameras[message.data.camera_id]?.status;
        update(message.data);
        if (before !== message.data.status) client.invalidateQueries({ queryKey: ["cameras"] });
      };
    }

    connect();
    return () => {
      left = true;
      onWatchedChange(() => {});
      clearTimeout(timer);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
      reset();
    };
  }, [enabled, client]);
}
