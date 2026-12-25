import type { ReactNode } from "react";
import { linkParts } from "../lib/post-text";

const linkText = (text: string) =>
  linkParts(text).map((part, index) =>
    typeof part === "string" ? (
      part
    ) : (
      <a key={index} href={part.href}>
        {part.name}
      </a>
    ),
  );

export function PostBody({ text }: { text: string }) {
  const lines = text.trim().split(/\r?\n/);
  const blocks: ReactNode[] = [];
  for (let i = 0; i < lines.length;) {
    const key = i;
    if (/^[-*] /.test(lines[i])) {
      const items = [];
      while (i < lines.length && /^[-*] /.test(lines[i])) {
        items.push(<li key={i}>{linkText(lines[i].slice(2))}</li>);
        i++;
      }
      blocks.push(<ul key={key}>{items}</ul>);
      continue;
    }
    const line = lines[i++];
    if (!line.trim()) continue;
    const heading = /^#{1,3} (.+)$/.exec(line);
    blocks.push(
      heading ? (
        <h2 key={key}>{linkText(heading[1])}</h2>
      ) : (
        <p key={key}>{linkText(line)}</p>
      ),
    );
  }
  return <div className="prose">{blocks}</div>;
}
