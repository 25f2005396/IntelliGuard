/** Splits the live video stream into messages. Mirrors backend/app/vision/protocol.py. */
export type FrameHeader = {
  camera_id: string;
  sequence: number;
  /** Seconds since 1970, on the server's clock. */
  captured_at: number;
  width: number;
  height: number;
};
export type StreamMessage = { header: FrameHeader | { type: "ping" }; payload: Uint8Array<ArrayBuffer> };

const MAX_MESSAGE = 33 * 1024 * 1024;

export class FrameParser {
  private chunks: Uint8Array[] = [];
  private size = 0;

  push(chunk: Uint8Array): StreamMessage[] {
    this.chunks.push(chunk);
    this.size += chunk.length;
    const messages: StreamMessage[] = [];
    while (this.size >= 8) {
      const prefix = new DataView(this.peek(8).buffer);
      const headerSize = prefix.getUint32(0);
      const total = 8 + headerSize + prefix.getUint32(4);
      if (total > MAX_MESSAGE) throw new Error("The video stream is out of step");
      if (this.size < total) break;
      const message = this.peek(total);
      this.drop(total);
      messages.push({
        header: JSON.parse(new TextDecoder().decode(message.subarray(8, 8 + headerSize))),
        payload: message.slice(8 + headerSize),
      });
    }
    return messages;
  }

  /** Copy the first bytes without joining everything that is buffered. */
  private peek(count: number): Uint8Array<ArrayBuffer> {
    const result = new Uint8Array(count);
    let offset = 0;
    for (const chunk of this.chunks) {
      const part = chunk.subarray(0, count - offset);
      result.set(part, offset);
      offset += part.length;
      if (offset === count) break;
    }
    return result;
  }

  private drop(count: number) {
    this.size -= count;
    while (count > 0) {
      const first = this.chunks[0]!;
      if (first.length > count) {
        this.chunks[0] = first.subarray(count);
        return;
      }
      count -= first.length;
      this.chunks.shift();
    }
  }
}
