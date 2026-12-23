import type { ReactNode } from "react";
import { plainClick } from "../lib/portal-location";

/** What goes above the plain rows: "Then this one", or "Then these 4". */
export const restTitle = (count: number) =>
  count === 1 ? "Then this one" : `Then these ${count}`;

/** The one thing to do next: a coloured area with a drawing, its deadline and one button. */
export function FirstItem({
  art,
  tile,
  label,
  title,
  detail,
  facts,
  action,
  href,
  open,
}: {
  art: ReactNode;
  tile: string;
  label: string;
  title: string;
  /** One more line, only where there is room for it. */
  detail?: string;
  facts: ReactNode;
  action: string;
  href: string;
  open: () => void;
}) {
  return (
    <div className="first-item" style={{ background: tile }}>
      {art}
      <div>
        <p>{label}</p>
        <h2>{title}</h2>
        {detail && <p className="first-detail">{detail}</p>}
        <p className="first-facts">{facts}</p>
      </div>
      <a
        className="button primary"
        href={href}
        aria-label={`${action}: ${title}`}
        onClick={(event) => plainClick(event, open)}
      >
        {action}
      </a>
    </div>
  );
}

/**
 * One of the others: its name, a detail below it, and its date or state on the right edge. With an
 * `action` that button is on the right, and the date goes below the detail.
 */
export function PlainRow({
  title,
  detail,
  state,
  action,
  href,
  open,
}: {
  title: string;
  detail: ReactNode;
  state: ReactNode;
  action?: string;
  href: string;
  open: () => void;
}) {
  return (
    <article className={`plain-row${action ? " has-action" : ""}`}>
      <a
        className="post-title"
        href={href}
        onClick={(event) => plainClick(event, open)}
      >
        {title}
      </a>
      <p>{detail}</p>
      <div className="plain-state">{state}</div>
      {action && (
        <a
          className="button"
          href={href}
          aria-label={`${action}: ${title}`}
          onClick={(event) => plainClick(event, open)}
        >
          {action}
        </a>
      )}
    </article>
  );
}
