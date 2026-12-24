import type { ReactNode } from "react";

function linkText(text: string) {
  return text
    .split(/(\[[^[\]\n]+\]\(https?:\/\/[^\s)]+\))/gi)
    .map((part, index) => {
      const match = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/i.exec(part);
      if (!match) return part;
      try {
        const url = new URL(match[2]);
        if (url.protocol !== "https:" && url.protocol !== "http:") return part;
        return (
          <a key={index} href={url.href}>
            {match[1]}
          </a>
        );
      } catch {
        return part;
      }
    });
}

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
