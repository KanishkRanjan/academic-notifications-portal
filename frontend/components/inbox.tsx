import { useState } from "react";
import { POST_KINDS, type Post } from "../lib/api";
import { inboxHref } from "../lib/content-navigation";
import { clockLabel, collegeDate, collegeToday, ZONE } from "../lib/documents";
import { plainClick } from "../lib/portal-location";
import { useConnection } from "../lib/saved";
import { dayName, excerpt } from "./announcements";
import { PageHeading, usePage } from "./interaction";
import { PageDrawing } from "./signed-out";
import { subjectNames } from "./subject-updates";

/** Everything sent to this person, newest first. Every notification looks the same. */
export function InboxPage({
  posts,
  open,
  markRead,
}: {
  posts: Post[];
  open: (post: Post) => void;
  markRead: (posts: Post[]) => Promise<void>;
}) {
  const page = usePage(posts);
  const [busy, setBusy] = useState(false);
  const { offline } = useConnection();
  const unread = posts.filter((post) => post.unread);
  const days = new Map<string, Post[]>();
  for (const post of page.rows) {
    const day = dayName(postedAt(post), "date");
    days.set(day, [...(days.get(day) ?? []), post]);
  }
  return (
    <div className="inbox-page">
      <PageHeading
        title="Your inbox"
        help={unread.length ? `${unread.length} unread` : undefined}
        actions={
          unread.length > 0 && (
            <button
              type="button"
              className="text-button"
              disabled={busy || offline}
              onClick={() => {
                setBusy(true);
                void markRead(unread).finally(() => setBusy(false));
              }}
            >
              Mark all as read
            </button>
          )
        }
      />
      {!posts.length && (
        <div className="first-list">
          <section className="first-none">
            <PageDrawing view="inbox" />
            <div>
              <h2>Nothing here yet</h2>
              <p>New posts from your college appear here.</p>
            </div>
          </section>
        </div>
      )}
      <div className="inbox">
        {[...days].map(([day, list]) => (
          <section key={day} aria-label={day}>
            <h2>
              {day}
              {(day === "Today" || day === "Yesterday") && (
                <span className="inbox-date">
                  {shortDate(postedAt(list[0]))}
                </span>
              )}
            </h2>
            <div>
              {list.map((post) => (
                <InboxRow
                  key={post.revision_id}
                  post={post}
                  open={() => open(post)}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
      {page.more}
    </div>
  );
}

const postedAt = (post: Post) =>
  post.at ?? post.published_at ?? post.effective_at;

function shortDate(value: string) {
  return new Date(value).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    timeZone: ZONE,
  });
}
function dueWords(post: Post) {
  if (!post.todo) return "";
  const { due } = post;
  if (!due) return "Needs a response";
  const next = post.requests.find((r) => !r.done && !r.closed);
  const label =
    Date.parse(due) < Date.now()
      ? "Was due"
      : next?.kind === "confirm"
        ? "Confirm by"
        : "Due";
  const when =
    collegeDate(due) === collegeToday()
      ? `today, ${clockLabel(due)}`
      : shortDate(due);
  return `${label} ${when}`;
}
function InboxRow({ post, open }: { post: Post; open: () => void }) {
  const at = postedAt(post);
  // A message about a meeting is short: what happened to it.
  const from =
    (post.meeting_id && post.summary) ||
    (post.kind === "subject" && subjectNames(post)) ||
    POST_KINDS[post.kind as keyof typeof POST_KINDS];
  const due = dueWords(post);
  const text = post.meeting_id ? "" : excerpt(post);
  return (
    <article className={`inbox-row${post.unread ? " unread" : ""}`}>
      <a
        className="post-title"
        href={inboxHref(post)}
        onClick={(event) => plainClick(event, open)}
      >
        {post.unread && <span className="visually-hidden">Unread: </span>}
        {post.title}
      </a>
      <time dateTime={at}>{clockLabel(at)}</time>
      <div className="inbox-info">
        <p>
          <span className="inbox-source">
            {post.reminded_at && "Reminder · "}
            {from}
          </span>
          {text && <span className="inbox-text">{text}</span>}
        </p>
        {due && <span className="inbox-due">{due}</span>}
      </div>
      {post.reminder_note && (
        <p className="inbox-note">Note from staff: {post.reminder_note}</p>
      )}
    </article>
  );
}
