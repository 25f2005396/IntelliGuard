/** Delivers live tracks to the pictures on screen, outside React because they change many times a second. */
export type LiveTrack = {
  number: number;
  class_name: string;
  confidence: number;
  /** x1, y1, x2, y2 as fractions of the picture. */
  box: [number, number, number, number];
  first_seen: number;
  /** 17 joints: x and y as fractions of the picture, and confidence. */
  pose?: [number, number, number][];
  activity?: string | null;
  with_person?: number;
  /** An enrolled person this may be. Only sent to people who may know. */
  name?: string;
};
export type TrackUpdate = { camera_id: string; session_id: string; captured_at: number; tracks: LiveTrack[] };
type Listener = (update: TrackUpdate) => void;

const listeners = new Map<string, Set<Listener>>();
let onChange: (cameraIds: string[]) => void = () => {};
let scheduled = false;

function announce() {
  // Once per batch of changes, because a page mounts and unmounts many tiles together.
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(() => {
    scheduled = false;
    onChange(watchedCameras());
  });
}

export const watchedCameras = () => [...listeners.keys()];

/** The connection uses this to tell the server which cameras are on screen. */
export function onWatchedChange(callback: typeof onChange) {
  onChange = callback;
}

export function listenToTracks(cameraId: string, listener: Listener) {
  const group = listeners.get(cameraId) ?? new Set();
  if (!group.size) {
    listeners.set(cameraId, group);
    announce();
  }
  group.add(listener);
  return () => {
    group.delete(listener);
    if (!group.size && listeners.get(cameraId) === group) {
      listeners.delete(cameraId);
      announce();
    }
  };
}

export function deliverTracks(update: TrackUpdate) {
  listeners.get(update.camera_id)?.forEach((listener) => listener(update));
}

type Point = { at: number; x: number; y: number };
const PATH_SECONDS = 4;

/** Remembers where each object recently stood. */
export class Paths {
  private session = "";
  private points = new Map<number, Point[]>();

  add({ session_id, captured_at, tracks }: TrackUpdate) {
    if (session_id !== this.session) {
      this.session = session_id;
      this.points.clear();
    }
    for (const { number, box } of tracks) {
      const path = this.points.get(number) ?? [];
      path.push({ at: captured_at, x: (box[0] + box[2]) / 2, y: box[3] });
      this.points.set(number, path);
    }
    for (const [number, path] of this.points) {
      const recent = path.filter((p) => captured_at - p.at <= PATH_SECONDS);
      if (recent.length) this.points.set(number, recent);
      else this.points.delete(number);
    }
  }

  of(number: number): Point[] {
    return this.points.get(number) ?? [];
  }
}

const PLURALS: Record<string, string> = { person: "people", bus: "buses" };

/** For example "3 people, 1 bus". */
export function countTracks(tracks: { class_name: string }[]): string {
  const counts = new Map<string, number>();
  for (const { class_name } of tracks) counts.set(class_name, (counts.get(class_name) ?? 0) + 1);
  return [...counts].map(([name, n]) => `${n} ${n === 1 ? name : (PLURALS[name] ?? `${name}s`)}`).join(", ");
}

/** Pairs of joints, in the order that the pose model numbers them. */
export const BONES = [[5, 7], [7, 9], [6, 8], [8, 10], [5, 6], [5, 11], [6, 12], [11, 12], [11, 13], [13, 15], [12, 14], [14, 16]] as const;
export const VISIBLE_JOINT = 0.4;

/** For example "person 3, walking" or "backpack 5 with 3". */
export function describeTrack({ class_name, number, activity, with_person, name }: LiveTrack): string {
  if (name) return `maybe ${name}${activity ? `, ${activity}` : ""}`;
  return `${class_name} ${number}${activity ? `, ${activity}` : ""}${with_person ? ` with ${with_person}` : ""}`;
}

/** Boxes are neutral on purpose: colours mean severity, and being seen is not an offence. */
export function drawTracks(
  canvas: HTMLCanvasElement,
  picture: { width: number; height: number },
  tracks: LiveTrack[],
  paths: Paths | null,
  skeletons = false,
) {
  const view = canvas.getBoundingClientRect();
  const scale = Math.min(view.width / picture.width, view.height / picture.height) * devicePixelRatio;
  const width = Math.round(picture.width * scale);
  const height = Math.round(picture.height * scale);
  if (!width || !height) return;
  // Drawn at screen resolution, so labels stay sharp whatever the size of the video.
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const context = canvas.getContext("2d")!;
  const unit = devicePixelRatio;
  context.clearRect(0, 0, width, height);
  context.font = `500 ${12 * unit}px "IBM Plex Sans", sans-serif`;
  context.textBaseline = "middle";
  context.lineJoin = "round";

  const outline = (trace: () => void, thickness: number) => {
    // A dark edge keeps the light line visible on bright pictures.
    for (const [color, extra] of [["rgb(0 0 0 / 0.6)", 2], ["#e6ebf3", 0]] as const) {
      context.beginPath();
      trace();
      context.strokeStyle = color;
      context.lineWidth = (thickness + extra) * unit;
      context.stroke();
    }
  };

  for (const track of tracks) {
    const path = paths?.of(track.number) ?? [];
    if (path.length > 1) outline(() => path.forEach((p) => context.lineTo(p.x * width, p.y * height)), 1.5);
  }
  for (const { box } of tracks) {
    outline(() => context.rect(box[0] * width, box[1] * height, (box[2] - box[0]) * width, (box[3] - box[1]) * height), 2);
  }
  if (skeletons)
    for (const { pose } of tracks) {
      if (!pose) continue;
      const seen = BONES.map(([a, b]) => [pose[a]!, pose[b]!] as const).filter(([a, b]) => a[2] >= VISIBLE_JOINT && b[2] >= VISIBLE_JOINT);
      if (!seen.length) continue;
      outline(
        () =>
          seen.forEach(([a, b]) => {
            context.moveTo(a[0] * width, a[1] * height);
            context.lineTo(b[0] * width, b[1] * height);
          }),
        2,
      );
    }
  // Labels come last, so no box runs through them.
  const placed: Label[] = [];
  for (const track of tracks) {
    const { box, confidence } = track;
    const text = `${describeTrack(track)}  ${Math.round(confidence * 100)}%`;
    const size = { width: context.measureText(text).width + 10 * unit, height: 18 * unit };
    const x = Math.max(0, Math.min(box[0] * width, width - size.width));
    const y = box[1] * height;
    const label = placeLabel({ x, y: y >= size.height ? y - size.height : y, ...size }, placed);
    placed.push(label);
    context.fillStyle = "rgb(11 16 24 / 0.85)";
    context.fillRect(label.x, label.y, label.width, label.height);
    context.fillStyle = "#e6ebf3";
    context.fillText(text, label.x + 5 * unit, label.y + label.height / 2);
  }
}

type Label = { x: number; y: number; width: number; height: number };

/** Moves a label down until it covers no other. */
export function placeLabel(label: Label, placed: Label[]): Label {
  let y = label.y;
  for (let attempt = 0; attempt <= placed.length; attempt++) {
    const hit = placed.find((p) => label.x < p.x + p.width && p.x < label.x + label.width && y < p.y + p.height && p.y < y + label.height);
    if (!hit) break;
    y = hit.y + hit.height;
  }
  return { ...label, y };
}
