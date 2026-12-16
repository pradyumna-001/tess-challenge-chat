import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MarkdownRenderer, prepareStreamingContent } from "../../src/components/MarkdownRenderer";

describe("prepareStreamingContent", () => {
  it("closes an open code fence", () => {
    expect(prepareStreamingContent("```py\nprint(1)")).toBe("```py\nprint(1)\n```\n");
  });

  it("leaves closed fences alone apart from the trailing newline", () => {
    expect(prepareStreamingContent("```py\nprint(1)\n```")).toBe("```py\nprint(1)\n```\n");
  });

  it("terminates a partial list line", () => {
    expect(prepareStreamingContent("- item")).toBe("- item\n");
  });

  it("closes an open tilde fence with tildes", () => {
    expect(prepareStreamingContent("~~~py\nprint(1)")).toBe("~~~py\nprint(1)\n~~~\n");
  });

  it("does not treat a fence line with an info string as a closer", () => {
    const content = "```md\n```py\nexemplo";
    expect(prepareStreamingContent(content)).toBe(content + "\n```\n");
  });

  it("handles two sequential fences, second left open", () => {
    const content = "```\na\n```\ntexto\n```\nb";
    expect(prepareStreamingContent(content)).toBe(content + "\n```\n");
  });
});

describe("MarkdownRenderer streaming", () => {
  it("renders partial markdown as structure while streaming, not raw text", () => {
    render(<MarkdownRenderer content={"- primeiro\n- segundo"} isStreaming />);
    expect(screen.getByText("primeiro")).toBeInTheDocument();
    expect(screen.getByText("segundo")).toBeInTheDocument();
    expect(screen.queryByText(/- primeiro/)).not.toBeInTheDocument();
  });

  it("renders code inside an unclosed fence while streaming", () => {
    render(<MarkdownRenderer content={"```python\nprint('oi')"} isStreaming />);
    expect(screen.getByText(/print\('oi'\)/)).toBeInTheDocument();
  });

  it("renders final content unchanged when not streaming", () => {
    render(<MarkdownRenderer content={"**negrito**"} />);
    expect(screen.getByText("negrito").tagName).toBe("STRONG");
  });
});
