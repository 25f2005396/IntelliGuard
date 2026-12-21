import { expect, test } from "vitest";
import { FrameParser } from "./frames";

function encode(header: object, payload: number[] = []) {
  const json = new TextEncoder().encode(JSON.stringify(header));
  const data = new Uint8Array(8 + json.length + payload.length);
  new DataView(data.buffer).setUint32(0, json.length);
  new DataView(data.buffer).setUint32(4, payload.length);
  data.set(json, 8);
  data.set(payload, 8 + json.length);
  return data;
}

const stream = new Uint8Array([...encode({ a: "é" }, [1, 2, 3]), ...encode({ type: "ping" }), ...encode({ b: 2 }, [9])]);

test.each([1, 2, 7, 13, stream.length])("messages are found whatever the chunk size (%i)", (size) => {
  const parser = new FrameParser();
  const found = [];
  for (let i = 0; i < stream.length; i += size) found.push(...parser.push(stream.slice(i, i + size)));
  expect(found.map((m) => [m.header, [...m.payload]])).toEqual([
    [{ a: "é" }, [1, 2, 3]],
    [{ type: "ping" }, []],
    [{ b: 2 }, [9]],
  ]);
});

test("nonsense is refused instead of filling memory", () => {
  expect(() => new FrameParser().push(new Uint8Array(8).fill(255))).toThrow("out of step");
});
