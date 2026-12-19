import { describe, expect, it } from "vitest";
import { parseSSEStream } from "../../src/api/client";

function streamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body);
}

async function collect(chunks: string[]) {
  const events = [];
  for await (const event of parseSSEStream(streamResponse(chunks))) {
    events.push(event);
  }
  return events;
}

// Backend contract (issue #65): token deltas are JSON strings
// (json.dumps(delta)) on exactly one data line, so newlines, leading
// spaces and JSON-looking text can never break frame boundaries.
describe("parseSSEStream JSON token deltas", () => {
  it("parses a JSON string delta", async () => {
    const events = await collect([
      'event: token\ndata: "olá\\nmundo"\n\n',
      'event: done\ndata: {"latency_ms": 5}\n\n',
    ]);
    expect(events[0]).toEqual({ type: "token", data: "olá\nmundo" });
    expect(events[1].type).toBe("done");
  });

  it("keeps blank lines and code fences inside a delta", async () => {
    const events = await collect([
      'event: token\ndata: "```python\\ndef soma(a, b):\\n\\n    return a + b\\n```"\n\n',
      'event: done\ndata: {"latency_ms": 5}\n\n',
    ]);
    expect(events[0]).toEqual({
      type: "token",
      data: "```python\ndef soma(a, b):\n\n    return a + b\n```",
    });
  });

  it("preserves leading spaces and leading newlines in deltas", async () => {
    const events = await collect([
      'event: token\ndata: " do Brasil"\n\n',
      'event: token\ndata: "\\n- Aumenta a disposição"\n\n',
    ]);
    expect(events[0]).toEqual({ type: "token", data: " do Brasil" });
    expect(events[1]).toEqual({
      type: "token",
      data: "\n- Aumenta a disposição",
    });
  });

  it("keeps JSON-looking deltas as strings", async () => {
    const events = await collect([
      'event: token\ndata: "42"\n\n',
      'event: token\ndata: "true"\n\n',
    ]);
    expect(events[0]).toEqual({ type: "token", data: "42" });
    expect(events[1]).toEqual({ type: "token", data: "true" });
  });

  it("handles a frame split across network chunks", async () => {
    const events = await collect([
      'event: token\ndata: "```python\\ndef soma(a, b):\\n',
      '    return a + b\\n```"\n\n',
      'event: done\ndata: {"latency_ms": 5}\n\n',
    ]);
    expect(events[0]).toEqual({
      type: "token",
      data: "```python\ndef soma(a, b):\n    return a + b\n```",
    });
    expect(events[1].type).toBe("done");
  });

  it("ignores heartbeat comment lines between frames", async () => {
    const events = await collect([
      'event: token\ndata: "olá"\n\n',
      ": heartbeat\n\n",
      'event: token\ndata: "mundo"\n\n',
      'event: done\ndata: {"latency_ms": 5}\n\n',
    ]);
    expect(events.map((e) => e.type)).toEqual(["token", "token", "done"]);
    expect(events[0]).toEqual({ type: "token", data: "olá" });
    expect(events[1]).toEqual({ type: "token", data: "mundo" });
  });

  it("flushes a trailing frame without a terminating blank line", async () => {
    const events = await collect(['event: token\ndata: "fim"']);
    expect(events[0]).toEqual({ type: "token", data: "fim" });
  });
});
