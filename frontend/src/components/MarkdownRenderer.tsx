import React from "react";
import ReactMarkdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import rehypeRaw from "rehype-raw";
import remarkGfm from "remark-gfm";

/**
 * MarkdownRenderer — safely renders markdown for assistant messages.
 *
 * Features:
 * - GFM support: tables, strikethrough, task lists, autolinks
 * - Sanitized HTML output (no raw HTML passthrough)
 * - Streaming-safe: incomplete constructs render as text until closed
 * - Custom components for Trilha identity styling
 * - Code blocks with copy button
 * - Links open in new tab with noopener
 * - Images blocked (security)
 */

// Custom sanitize schema - allows common markdown elements but blocks dangerous ones
const sanitizeSchema: Record<string, any> = {
  tagNames: [
    "h1", "h2", "h3", "h4", "h5", "h6",
    "p", "br", "strong", "em", "del", "u",
    "ul", "ol", "li", "dl", "dt", "dd",
    "blockquote", "pre", "code",
    "a", "img",
    "table", "thead", "tbody", "tr", "th", "td",
    "hr", "div", "span",
  ],
  attributes: {
    "*": ["className"],
    a: ["href", "rel", "target", "title"],
    img: ["src", "alt", "title", "width", "height"],
    th: ["align", "scope"],
    td: ["align"],
    code: ["className"],
    pre: ["className"],
  },
  clobberPrefix: "user-content-",
  allowedSchemes: ["http", "https", "mailto"],
  allowComments: false,
  allowDoctypes: false,
};

/**
 * Copy button for code blocks
 */
function CopyButton({ children }: { children: React.ReactNode }) {
  const [copied, setCopied] = React.useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(typeof children === "string" ? children : "");
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API not available or denied
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      aria-label={copied ? "Copiado!" : "Copiar código"}
      title={copied ? "Copiado!" : "Copiar código"}
      style={{
        position: "absolute",
        top: "var(--space-2)",
        right: "var(--space-2)",
        padding: "var(--space-1) var(--space-2)",
        fontSize: "var(--text-xs)",
        fontFamily: "var(--font-body)",
        fontWeight: "var(--weight-medium)",
        color: "var(--color-muted)",
        backgroundColor: "transparent",
        border: "1px solid var(--color-border)",
        borderRadius: "var(--radius-sm)",
        cursor: "pointer",
        opacity: copied ? 1 : 0.6,
        transition: "opacity var(--transition-fast), color var(--transition-fast)",
        zIndex: 1,
      }}
      onMouseEnter={(e) => {
        e.currentTarget.style.opacity = "1";
        e.currentTarget.style.color = "var(--color-ink)";
      }}
      onMouseLeave={(e) => {
        if (!copied) {
          e.currentTarget.style.opacity = "0.6";
          e.currentTarget.style.color = "var(--color-muted)";
        }
      }}
    >
      {copied ? "✓ Copiado" : "📋 Copiar"}
    </button>
  );
}

/**
 * Custom component renderers for Trilha identity
 * Using a more permissive type to avoid strict HTML prop type mismatches
 */
const components = {
  // Headings - use display serif
  h1: ({ children }: { children: React.ReactNode }) => (
    <h1 style={{
      fontFamily: "var(--font-display)",
      fontSize: "var(--text-2xl)",
      fontWeight: "var(--weight-semibold)",
      lineHeight: "var(--leading-tight)",
      color: "var(--color-ink)",
      margin: "var(--space-4) 0 var(--space-2)",
    }}>{children}</h1>
  ),
  h2: ({ children }: { children: React.ReactNode }) => (
    <h2 style={{
      fontFamily: "var(--font-display)",
      fontSize: "var(--text-xl)",
      fontWeight: "var(--weight-semibold)",
      lineHeight: "var(--leading-tight)",
      color: "var(--color-ink)",
      margin: "var(--space-4) 0 var(--space-2)",
    }}>{children}</h2>
  ),
  h3: ({ children }: { children: React.ReactNode }) => (
    <h3 style={{
      fontFamily: "var(--font-display)",
      fontSize: "var(--text-lg)",
      fontWeight: "var(--weight-semibold)",
      lineHeight: "var(--leading-tight)",
      color: "var(--color-ink)",
      margin: "var(--space-3) 0 var(--space-2)",
    }}>{children}</h3>
  ),
  h4: ({ children }: { children: React.ReactNode }) => (
    <h4 style={{
      fontFamily: "var(--font-display)",
      fontSize: "var(--text-base)",
      fontWeight: "var(--weight-semibold)",
      lineHeight: "var(--leading-tight)",
      color: "var(--color-ink)",
      margin: "var(--space-3) 0 var(--space-1)",
    }}>{children}</h4>
  ),

  // Paragraphs
  p: ({ children }: { children: React.ReactNode }) => (
    <p style={{
      margin: "var(--space-2) 0",
      lineHeight: "var(--leading-relaxed)",
    }}>{children}</p>
  ),

  // Strong/emphasis
  strong: ({ children }: { children: React.ReactNode }) => (
    <strong style={{ fontWeight: "var(--weight-semibold)" }}>{children}</strong>
  ),
  em: ({ children }: { children: React.ReactNode }) => (
    <em style={{ fontStyle: "italic" }}>{children}</em>
  ),
  del: ({ children }: { children: React.ReactNode }) => (
    <del style={{ color: "var(--color-muted)" }}>{children}</del>
  ),

  // Lists
  ul: ({ children }: { children: React.ReactNode }) => (
    <ul style={{
      margin: "var(--space-2) 0 var(--space-2) var(--space-6)",
      padding: 0,
      listStyle: "disc",
      lineHeight: "var(--leading-relaxed)",
    }}>{children}</ul>
  ),
  ol: ({ children, start }: { children: React.ReactNode; start?: number }) => (
    <ol style={{
      margin: "var(--space-2) 0 var(--space-2) var(--space-6)",
      padding: 0,
      listStyle: "decimal",
      lineHeight: "var(--leading-relaxed)",
    }} start={start}>{children}</ol>
  ),
  li: ({ children }: { children: React.ReactNode }) => (
    <li style={{
      margin: "var(--space-1) 0",
      paddingLeft: "var(--space-2)",
    }}>{children}</li>
  ),

  // Links - accent color, open in new tab
  a: ({ href, children, title, ...props }: { href: string; children: React.ReactNode; title?: string; [key: string]: any }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={title}
      style={{
        color: "var(--color-accent)",
        textDecoration: "underline",
        textUnderlineOffset: "2px",
        textDecorationColor: "var(--color-accent)",
        ...props,
      }}
    >
      {children}
    </a>
  ),

  // Blockquotes
  blockquote: ({ children }: { children: React.ReactNode }) => (
    <blockquote style={{
      margin: "var(--space-3) 0",
      padding: "var(--space-2) var(--space-4)",
      borderLeft: "3px solid var(--color-primary)",
      backgroundColor: "var(--color-primary-light)",
      borderRadius: "0 var(--radius-md) var(--radius-md) 0",
      color: "var(--color-ink)",
      fontStyle: "italic",
    }}>{children}</blockquote>
  ),

  // Horizontal rule
  hr: () => (
    <hr style={{
      border: "none",
      borderTop: "1px solid var(--color-border)",
      margin: "var(--space-4) 0",
    }} />
  ),

  // Tables
  table: ({ children }: { children: React.ReactNode }) => (
    <div style={{ overflowX: "auto", margin: "var(--space-3) 0" }}>
      <table style={{
        width: "100%",
        borderCollapse: "collapse",
        fontSize: "var(--text-sm)",
      }}>
        {children}
      </table>
    </div>
  ),
  thead: ({ children }: { children: React.ReactNode }) => (
    <thead style={{ borderBottom: "2px solid var(--color-border)" }}>{children}</thead>
  ),
  tbody: ({ children }: { children: React.ReactNode }) => <tbody>{children}</tbody>,
  tr: ({ children, rowIndex }: { children: React.ReactNode; rowIndex?: number }) => (
    <tr style={{
      backgroundColor: (rowIndex ?? 0) % 2 === 0 ? "var(--color-bg)" : "transparent",
    }}>{children}</tr>
  ),
  th: ({ children, align }: { children: React.ReactNode; align?: string }) => (
    <th style={{
      padding: "var(--space-2) var(--space-3)",
      textAlign: (align as React.CSSProperties["textAlign"]) || "left",
      fontWeight: "var(--weight-semibold)",
      borderBottom: "1px solid var(--color-border)",
      color: "var(--color-ink)",
    }}>{children}</th>
  ),
  td: ({ children, align }: { children: React.ReactNode; align?: string }) => (
    <td style={{
      padding: "var(--space-2) var(--space-3)",
      textAlign: (align as React.CSSProperties["textAlign"]) || "left",
      borderBottom: "1px solid var(--color-border)",
      color: "var(--color-ink)",
    }}>{children}</td>
  ),

  // Inline code
  code: ({ children, inline, className }: { children: React.ReactNode; inline?: boolean; className?: string }) => {
    // Only apply inline styling for inline code (not code inside pre)
    if (inline) {
      return (
        <code style={{
          fontFamily: "var(--font-mono)",
          fontSize: "0.9em",
          backgroundColor: "var(--color-primary-light)",
          color: "var(--color-primary)",
          padding: "0.15em 0.4em",
          borderRadius: "var(--radius-sm)",
        }}>{children}</code>
      );
    }
    // For fenced code blocks, render children as-is (handled by pre)
    return <code className={className}>{children}</code>;
  },

  // Fenced code blocks with copy button
  pre: ({ children }: { children: React.ReactNode }) => {
    const codeString = typeof children === "object" && children !== null && "props" in children
      ? String((children as React.ReactElement).props?.children ?? "")
      : String(children);

    return (
      <pre style={{
        position: "relative",
        margin: "var(--space-3) 0",
        padding: "var(--space-4)",
        backgroundColor: "var(--color-tool-card-bg)",
        border: "1px solid var(--color-tool-card-border)",
        borderRadius: "var(--radius-lg)",
        overflowX: "auto",
        fontFamily: "var(--font-mono)",
        fontSize: "var(--text-sm)",
        lineHeight: "var(--leading-relaxed)",
        color: "var(--color-ink)",
      }}>
        <CopyButton>{codeString}</CopyButton>
        {children}
      </pre>
    );
  },

  // Images - blocked for security
  img: () => (
    <span style={{
      display: "inline-flex",
      alignItems: "center",
      gap: "var(--space-1)",
      padding: "var(--space-1) var(--space-2)",
      fontSize: "var(--text-xs)",
      color: "var(--color-muted)",
      backgroundColor: "var(--color-disabled-bg)",
      border: "1px dashed var(--color-disabled-border)",
      borderRadius: "var(--radius-sm)",
    }}>
      🖼️ Imagem bloqueada
    </span>
  ),
};

/**
 * While streaming, the tail of the content is often a partial markdown
 * construct (an unclosed code fence, a list item without its newline).
 * Rendered as-is, partial constructs show as raw text. Closing the open
 * fence and terminating the last line lets the parser render what has
 * arrived so far; the final render (isStreaming=false) is untouched.
 *
 * Fence tracking follows the CommonMark rule: a fence opens with ``` or
 * ~~~ (optionally followed by an info string) and closes only with a
 * fence of the same marker and no info string — so a ``` line inside a
 * code block (which carries no closing role while a fence is open with
 * an info string... ) is handled by state, not by counting.
 */
export function prepareStreamingContent(content: string): string {
  let openFence: string | null = null;
  for (const line of content.split("\n")) {
    const fenceMatch = line.match(/^(```|~~~)(.*)$/);
    if (!fenceMatch) continue;
    const [, marker, info] = fenceMatch;
    if (openFence === null) {
      openFence = marker;
    } else if (marker === openFence && info.trim() === "") {
      openFence = null;
    }
  }
  let prepared = content;
  if (openFence !== null) {
    prepared += `\n${openFence}`;
  }
  if (!prepared.endsWith("\n")) {
    prepared += "\n";
  }
  return prepared;
}

/**
 * MarkdownRenderer component
 *
 * @param content - Markdown content to render
 * @param isStreaming - If true, enables streaming-safe mode (rehypeRaw)
 */

export function MarkdownRenderer({
  content,
  isStreaming = false,
}: {
  content: string;
  isStreaming?: boolean;
}) {
  if (!content.trim()) return null;

  const renderedContent = isStreaming ? prepareStreamingContent(content) : content;

  return (
    <div style={{ width: "100%" }}>
      <ReactMarkdown
        components={components as any}
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[
          [rehypeSanitize, sanitizeSchema],
          isStreaming && rehypeRaw, // Allow partial constructs during streaming
        ].filter(Boolean) as any}
      >
        {renderedContent}
      </ReactMarkdown>
    </div>
  );
}

export default MarkdownRenderer;