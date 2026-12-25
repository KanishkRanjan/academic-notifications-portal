/** An address inside round brackets, of the length a post may link to. It may have brackets of its own. */
const ADDRESS = String.raw`(?:[^\s()]|\([^\s()]*\)|\(){0,2000}`;
const LINK = String.raw`\[([^[\]\n]+)\]\((https?:\/\/${ADDRESS})\)`;

/** A line of a message in parts: words, and links with a name. */
export function linkParts(text: string) {
  const parts: (string | { name: string; href: string })[] = [];
  let end = 0;
  for (const match of text.matchAll(new RegExp(LINK, "gi"))) {
    try {
      const { href } = new URL(match[2]);
      parts.push(text.slice(end, match.index), { name: match[1], href });
      end = match.index + match[0].length;
    } catch {
      // Not an address, so it stays as it was typed.
    }
  }
  return [...parts, text.slice(end)].filter((part) => part !== "");
}

/** The start of a message as plain words, without its headings, list marks and links. */
export const opening = (body: string) =>
  // One or two lines need no more, and a long text of only brackets would take seconds.
  body
    .slice(0, 4000)
    .replace(/^\s*#+\s.*$/gm, "")
    .replace(new RegExp(String.raw`\[([^\]]+)\]\(${ADDRESS}\)`, "g"), "$1")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 240);
