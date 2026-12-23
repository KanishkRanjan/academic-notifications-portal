import type { MouseEvent, ReactNode } from "react";
import { Check, Clock } from "lucide-react";
import { dateLabel, POST_KINDS, type Post } from "../lib/api";
import { updatePortalParams } from "../lib/portal-location";
import { portalPaths } from "../lib/content-navigation";
import { moment } from "../lib/reports";
import { PostIcon } from "./post-icon";
import { subjectNames } from "./subject-updates";

/** The most cards above the list. "See all" opens the rest on their own. */
const CARDS = 3;

const KINDS = [
  { type: "", label: "All" },
  { type: "general", label: "Announcements" },
  { type: "exam", label: "Exams" },
  { type: "policy", label: "Policies" },
];

const hrefOf = (post: Post, onPolicies = false) =>
  onPolicies
    ? `${portalPaths.policy}?post=${post.id}`
    : `${post.kind === "subject" ? portalPaths.subject : portalPaths.general}?post=${post.id}${
        post.announcement_notice
          ? `&revision=${post.revision_id}&source=notice`
          : ""
      }`;

/** Opens in the page on a plain click, and in a new tab when the reader asks for one. */
export function plainClick(event: MouseEvent, open: () => void) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  open();
}

/** The start of a message as plain words, without its headings, list marks and links. */
export const opening = (body: string) =>
  body
    .replace(/^\s*#+\s.*$/gm, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s*-\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 240);

/** One or two lines about a post: its summary, or the start of its message. */
function excerpt(post: Post) {
  const summary = post.summary.trim();
  if (summary && summary !== post.title.trim()) return summary;
  const text = opening(post.body);
  return text === summary ? "" : text;
}

/** What the first thing left to do is called on its button. */
export function nextStep(post: Post) {
  const next = post.requests.find((r) => !r.done && !r.closed);
  switch (next?.kind) {
    case "confirm":
      return "Read and confirm";
    case "reply":
      return next.options.length ? "Choose an answer" : "Write a reply";
    case "form":
      return "Fill in the form";
    case "poll":
      return "Answer the poll";
    default:
      return "See what to do";
  }
}

/** "Tuesday, 22 December", "Tue, 22 Dec", or "22 Dec" for a day alone. */
export function dayName(
  value: string,
  length: "long" | "short" | "date" = "long",
) {
  const day = new Date(value);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (day.toDateString() === today.toDateString()) return "Today";
  if (day.toDateString() === yesterday.toDateString()) return "Yesterday";
  return day.toLocaleDateString("en-IN", {
    weekday: length === "date" ? undefined : length,
    day: "numeric",
    month: length === "long" ? "long" : "short",
    ...(day.getFullYear() !== today.getFullYear() && { year: "numeric" }),
  });
}

export function Due({ at }: { at: string }) {
  const late = Date.parse(at) < Date.now();
  return (
    <span className="announcement-due">
      <Clock size={15} aria-hidden="true" />
      <span>
        {late ? "Was due" : "Due"} <time dateTime={at}>{moment(at)}</time>
      </span>
    </span>
  );
}

/**
 * What this student still has to answer, soonest first: up to three cards on a wide screen and one
 * short list on a phone. With `all` it is every one of them, as rows like the page's own list.
 * Policies have no icons, so that page says which category each one is in with `categoryOf`.
 */
export function NeedsResponse({
  posts,
  all = false,
  categoryOf,
  open,
}: {
  posts: Post[];
  all?: boolean;
  categoryOf?: (post: Post) => ReactNode;
  open: (post: Post) => void;
}) {
  if (!posts.length) return null;
  if (all)
    return (
      <section
        className={`announcement-list${posts[0].kind === "subject" ? " subject-list" : ""}`}
        aria-label="Needs your response"
      >
        {posts.map((post) => (
          <AnnouncementRow
            key={post.revision_id}
            post={post}
            highlighted={false}
            showDate={false}
            open={() => open(post)}
          />
        ))}
      </section>
    );
  return (
    <section className="response-section" aria-labelledby="response-heading">
      <div className="response-box">
        <div className="section-heading">
          <h2 id="response-heading">Needs your response</h2>
          {posts.length > CARDS && (
            <button
              type="button"
              className="text-button"
              onClick={() => {
                updatePortalParams({ type: "todo" });
                window.scrollTo(0, 0);
              }}
            >
              See all {posts.length}
            </button>
          )}
        </div>
        <ul className="response-cards">
          {posts.slice(0, CARDS).map((post) => {
            const subject = subjectNames(post);
            return (
              <li key={post.revision_id}>
                {categoryOf?.(post) ?? <PostIcon name={post.icon} />}
                {post.due ? (
                  <Due at={post.due} />
                ) : (
                  !categoryOf && (
                    <span className="muted small">No deadline</span>
                  )
                )}
                {subject && <span className="response-subject">{subject}</span>}
                <h3>{post.title}</h3>
                <p>
                  {categoryOf
                    ? post.description || opening(post.body)
                    : excerpt(post)}
                </p>
                <a
                  className="button primary"
                  href={hrefOf(post, !!categoryOf)}
                  aria-label={`${nextStep(post)}: ${post.title}`}
                  onClick={(event) => plainClick(event, () => open(post))}
                >
                  <span>{nextStep(post)}</span>
                </a>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}

/** Shows only the kinds that are in the list, and nothing when there is one kind. */
export function AnnouncementKinds({
  posts,
  selected,
}: {
  posts: Post[];
  selected: string;
}) {
  const kinds = KINDS.filter(
    ({ type }) =>
      !type || type === selected || posts.some((post) => post.kind === type),
  );
  if (kinds.length < 3) return null;
  return (
    <div className="announcement-kinds" role="group" aria-label="Show">
      {kinds.map(({ type, label }) => (
        <button
          key={type}
          type="button"
          aria-pressed={selected === type}
          onClick={() => updatePortalParams({ type: type || null })}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** One post in a list. The Examinations page has no day headings, so its rows end with the date. */
export function AnnouncementRow({
  post,
  highlighted,
  showDate,
  onExams = false,
  open,
}: {
  post: Post;
  highlighted: boolean;
  showDate: boolean;
  onExams?: boolean;
  open: () => void;
}) {
  const posted = post.published_at ?? post.effective_at;
  const mine = post.eligible && !post.excused && post.requests.length > 0;
  const done = mine && post.requests.every((r) => r.done);
  const due = post.todo ? post.due : post.deadline;
  // Someone who has nothing left to do is told only about a deadline that is still ahead.
  const showDue = !done && !!due && (post.todo || Date.parse(due) > Date.now());
  const asks =
    !done && post.requests.length > 0 && (post.todo || !post.eligible);
  const status = done || showDue || asks;
  const subject = post.kind === "subject" ? subjectNames(post) : "";
  const collegeWide = post.audience_keys.includes("college");
  // A subject's own name already says who the post is for, unless it is for some of its batches.
  const narrow = post.audience_keys.some((key) => key.includes("/"));
  const details = [
    post.mandatory && <strong key="required">Required notification</strong>,
    post.announcement_notice && !onExams && (
      <span key="kind">
        {POST_KINDS[post.kind as keyof typeof POST_KINDS]}, effective{" "}
        {dateLabel(post.effective_at)}
      </span>
    ),
    post.reminder_of && <span key="reminder">Reminder</span>,
    (subject ? narrow : (status || onExams) && !collegeWide) && (
      <span key="audience">{post.audience}</span>
    ),
    (showDate || (onExams && status)) && (
      <span className={subject ? undefined : "wide-only"} key="date">
        Posted <time dateTime={posted}>{dateLabel(posted)}</time>
      </span>
    ),
    ...post.topics.map((topic) => (
      <span className="badge" key={topic.id}>
        {topic.label}
      </span>
    )),
  ].filter(Boolean);
  return (
    <article
      id={`notice-${post.revision_id}`}
      className={`announcement-row${subject ? " with-subject" : ""}${onExams ? " with-date" : ""}${highlighted ? " highlighted" : ""}`}
    >
      <PostIcon name={post.icon} />
      <time className="announcement-when phone-only" dateTime={posted}>
        {dayName(posted, "short")}
      </time>
      <div className="announcement-copy">
        <a
          className="post-title"
          href={onExams ? `${portalPaths.exam}?post=${post.id}` : hrefOf(post)}
          onClick={(event) => plainClick(event, open)}
        >
          {post.title}
        </a>
        <p className="announcement-excerpt">{excerpt(post)}</p>
        {details.length > 0 && (
          <p className="announcement-details">{details}</p>
        )}
      </div>
      <div className="announcement-status">
        {subject && <span>{subject}</span>}
        {done ? (
          <span className="ack-done">
            <Check size={15} aria-hidden="true" /> Done
          </span>
        ) : showDue ? (
          <Due at={due!} />
        ) : asks ? (
          <span className="ack-pending">Needs a response</span>
        ) : onExams ? (
          <time dateTime={posted}>{dayName(posted, "date")}</time>
        ) : (
          !subject && (
            <span className={collegeWide ? "wide-only" : ""}>
              {post.audience}
            </span>
          )
        )}
      </div>
    </article>
  );
}
