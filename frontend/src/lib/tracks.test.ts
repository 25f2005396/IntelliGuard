import { expect, test, vi } from "vitest";
import { countTracks, deliverTracks, describeTrack, listenToTracks, onWatchedChange, Paths, placeLabel, type TrackUpdate } from "./tracks";

const update = (at: number, x: number, session = "s"): TrackUpdate => ({
  camera_id: "a",
  session_id: session,
  captured_at: at,
  tracks: [{ number: 1, class_name: "person", confidence: 0.9, box: [x, 0.2, x + 0.2, 0.8], first_seen: 0 }],
});

test("the server is told once about all cameras on screen", async () => {
  const told = vi.fn();
  onWatchedChange(told);
  const heard = vi.fn();
  const leave = [listenToTracks("a", heard), listenToTracks("a", heard), listenToTracks("b", heard)];
  await Promise.resolve();
  expect(told.mock.calls).toEqual([[["a", "b"]]]);
  deliverTracks(update(1, 0));
  expect(heard).toHaveBeenCalledTimes(1);
  leave[0]!();
  leave[1]!();
  await Promise.resolve();
  expect(told).toHaveBeenLastCalledWith(["b"]);
  leave[2]!();
});

test("paths follow the feet, fade after some seconds and never join two sessions", () => {
  const paths = new Paths();
  for (let i = 0; i <= 10; i++) paths.add(update(i, i / 20));
  expect(paths.of(1).map((p) => p.at)).toEqual([6, 7, 8, 9, 10]);
  expect(paths.of(1).at(-1)).toMatchObject({ x: 0.6, y: 0.8 });
  paths.add(update(11, 0, "other"));
  expect(paths.of(1)).toHaveLength(1);
});

test("counts read naturally", () => {
  const named = (...names: string[]) => names.map((class_name) => ({ class_name }));
  expect(countTracks(named("person", "bus", "person"))).toBe("2 people, 1 bus");
  expect(countTracks(named("person", "car", "car"))).toBe("1 person, 2 cars");
  expect(countTracks([])).toBe("");
});

test("labels say what is known, and names stay a guess", () => {
  const track = update(0, 0).tracks[0]!;
  expect(describeTrack({ ...track, activity: "walking" })).toBe("person 1, walking");
  expect(describeTrack({ ...track, class_name: "backpack", with_person: 4 })).toBe("backpack 1 with 4");
  expect(describeTrack({ ...track, name: "Ada", activity: null })).toBe("maybe Ada");
});

test("labels never cover each other", () => {
  const at = (x: number, y: number) => ({ x, y, width: 50, height: 18 });
  const placed = [at(0, 0)];
  for (const label of [at(10, 5), at(20, 8), at(200, 0)]) placed.push(placeLabel(label, placed));
  expect(placed.map((p) => p.y)).toEqual([0, 18, 36, 0]);
});
