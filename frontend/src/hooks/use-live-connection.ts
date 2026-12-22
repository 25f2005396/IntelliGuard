import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { freshToken } from "@/lib/api";
import { deliverTracks, onWatchedChange, watchedCameras } from "@/lib/tracks";
import { SEVERITIES } from "@/lib/security";
import { useLive } from "@/store/live";
import { showNotification } from "@/store/notify";
import { useToasts } from "@/store/toasts";
import type { Alert } from "@/types/api";

/** Keeps one WebSocket open while signed in and reconnects when it drops. */
export function useLiveConnection(enabled: boolean) {
  const client = useQueryClient();
  const router = useRouter();
  useEffect(() => {
    if (!enabled) return;
    const { replace, update, setDetector, setPeople, interrupt, reset } = useLive.getState();
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let delay = 1000;
    let left = false;

    // Several events may arrive together. One refresh is enough for all of them.
    const stale = new Set<string>();
    let refreshing: ReturnType<typeof setTimeout> | undefined;
    const refresh = (...keys: string[]) => {
      keys.forEach((key) => stale.add(key));
      refreshing ??= setTimeout(() => {
        refreshing = undefined;
        stale.forEach((key) => client.invalidateQueries({ queryKey: [key] }));
        stale.clear();
      }, 300);
    };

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
        if (message.channel === "camera.people") return setPeople(message.data.camera_id, message.data.people);
        if (message.channel === "events") return refresh("events", "incidents", "evidence", "overview");
        if (message.channel === "associations") return refresh("movements");
        if (message.channel === "incidents") return refresh("incidents", "alerts", "overview");
        if (message.channel === "alerts") {
          const alert: Alert = message.data;
          useToasts.getState().show(`${alert.camera_name}: ${alert.message}`, SEVERITIES[alert.severity].tone, `/incidents/${alert.incident_id}`);
          showNotification(alert, () => router.push(`/incidents/${alert.incident_id}`));
          return refresh("alerts", "incidents", "overview");
        }
        if (message.channel !== "camera.status") return;
        if (message.type === "snapshot") {
          delay = 1000;
          replace(message.data);
          // Anything may have changed while there was no connection.
          refresh("cameras", "events", "incidents", "alerts", "evidence", "overview");
          return;
        }
        const before = useLive.getState().cameras[message.data.camera_id]?.status;
        update(message.data);
        if (before !== message.data.status) refresh("cameras", "overview");
      };
    }

    connect();
    return () => {
      left = true;
      onWatchedChange(() => {});
      clearTimeout(timer);
      clearTimeout(refreshing);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
      reset();
    };
  }, [enabled, client, router]);
}
