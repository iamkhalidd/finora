import { Fragment } from "react";

/* The assistant answers in plain text: paragraphs split by blank lines, and lists made
   of "- " or "1. " lines. This lays that out properly instead of one dense block. */

type Block =
  | { kind: "p"; lines: string[] }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] };

const BULLET = /^\s*(?:[-•*]|·)\s+(.*)$/;
const NUMBERED = /^\s*\d{1,2}[.)]\s+(.*)$/;

function blocks(text: string): Block[] {
  const out: Block[] = [];
  for (const line of text.replace(/\r\n/g, "\n").split("\n")) {
    const last = out[out.length - 1];
    const bullet = line.match(BULLET);
    const numbered = !bullet && line.match(NUMBERED);
    if (!line.trim()) {
      out.push({ kind: "p", lines: [] }); // a break; empty paragraphs are dropped below
    } else if (bullet) {
      if (last?.kind === "ul") last.items.push(bullet[1]);
      else out.push({ kind: "ul", items: [bullet[1]] });
    } else if (numbered) {
      if (last?.kind === "ol") last.items.push(numbered[1]);
      else out.push({ kind: "ol", items: [numbered[1]] });
    } else if (last?.kind === "p") {
      last.lines.push(line.trim());
    } else {
      out.push({ kind: "p", lines: [line.trim()] });
    }
  }
  return out.filter((b) => (b.kind === "p" ? b.lines.length > 0 : b.items.length > 0));
}

/** **bold** from the model shows as bold, not asterisks. */
function inline(text: string) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i} className="font-bold">{part}</strong> : <Fragment key={i}>{part}</Fragment>));
}

export default function RichText({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-3 break-words">
      {blocks(text).map((b, i) => {
        if (b.kind === "ul") {
          return (
            <ul key={i} className="flex flex-col gap-1.5">
              {b.items.map((item, j) => (
                <li key={j} className="flex gap-2.5">
                  <span className="mt-[0.6em] w-1.5 h-1.5 rounded-full bg-primary shrink-0" aria-hidden />
                  <span className="min-w-0">{inline(item)}</span>
                </li>
              ))}
            </ul>
          );
        }
        if (b.kind === "ol") {
          return (
            <ol key={i} className="flex flex-col gap-1.5">
              {b.items.map((item, j) => (
                <li key={j} className="flex gap-2.5">
                  <span className="w-5 shrink-0 text-right font-bold text-primary tabular-nums">{j + 1}.</span>
                  <span className="min-w-0">{inline(item)}</span>
                </li>
              ))}
            </ol>
          );
        }
        return (
          <p key={i}>
            {b.lines.map((line, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                {inline(line)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
