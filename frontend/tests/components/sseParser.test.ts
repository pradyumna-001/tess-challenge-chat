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

describe("parseSSEStream token deltas with newlines", () => {
  it("reattaches continuation lines of a raw delta", async () => {
    const events = await collect([
      "event: token\ndata: - primeiro\n- segundo\n\n",
      "event: done\ndata: {\"latency_ms\": 5}\n\n",
    ]);
    expect(events[0]).toEqual({ type: "token", data: "- primeiro\n- segundo" });
    expect(events[1].type).toBe("done");
  });

  it("keeps a blank line inside a delta instead of flushing early", async () => {
    const events = await collect([
      "event: token\ndata: ```python\ndef soma(a, b):\n\n    return a + b\n```\n\n",
      "event: done\ndata: {\"latency_ms\": 5}\n\n",
    ]);
    expect(events[0]).toEqual({
      type: "token",
      data: "```python\ndef soma(a, b):\n\n    return a + b\n```",
    });
  });

  it("still parses JSON token payloads", async () => {
    const events = await collect([
      'event: token\ndata: "olá\\nmundo"\n\n',
    ]);
    expect(events[0]).toEqual({ type: "token", data: "olá\nmundo" });
  });

  it("preserves leading spaces in deltas", async () => {
    const events = await collect(["event: token\ndata:  do Brasil\n\n"]);
    expect(events[0]).toEqual({ type: "token", data: " do Brasil" });
  });
});

describe("parseSSEStream deltas starting with newlines", () => {
  it("keeps continuation lines when the delta starts with a newline", async () => {
    const events = await collect([
      "event: token\ndata: \n- Aumenta a disposição\n\n",
      "event: done\ndata: {\"latency_ms\": 5}\n\n",
    ]);
    expect(events[0]).toEqual({ type: "token", data: "\n- Aumenta a disposição" });
  });

  it("keeps a delta that is only a newline plus text split across chunks", async () => {
    const events = await collect([
      "event: token\ndata: ```python\ndef soma(a, b):\n",
      "    return a + b\n```\n\n",
      "event: done\ndata: {\"latency_ms\": 5}\n\n",
    ]);
    expect(events[0]).toEqual({
      type: "token",
      data: "```python\ndef soma(a, b):\n    return a + b\n```",
    });
  });
});
