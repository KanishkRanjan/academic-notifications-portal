import { useState } from "react";
import { POST_KINDS, type Post } from "../lib/api";
import { inboxHref } from "../lib/content-navigation";
import { clockLabel, collegeDate, collegeToday, ZONE } from "../lib/documents";
import { plainClick } from "../lib/portal-location";
import { useConnection } from "../lib/saved";
import { dayName, excerpt } from "./announcements";
import { PageHeading } from "./interaction";
import { MEETING_TILE } from "./meetings";
import { PostArt, postTile } from "./post-art";
import { PageDrawing } from "./signed-out";
import { subjectNames } from "./subject-updates";

/** How many are on the page before "Show older". */
const SHOWN = 30;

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
  const [shown, setShown] = useState(SHOWN);
  const [busy, setBusy] = useState(false);
  const { offline } = useConnection();
  const unread = posts.filter((post) => post.unread);
  const days = new Map<string, Post[]>();
  for (const post of posts.slice(0, shown)) {
    const name = dayName(postedAt(post), "date");
    const day = ["Today", "Yesterday"].includes(name) ? name : "Earlier";
    days.set(day, [...(days.get(day) ?? []), post]);
  }
  return (
    <>
      <PageHeading
        title="Your inbox"
        actions={
          unread.length > 0 && (
            <button
              type="button"
              className="text-button mark-read"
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
            <h2>{day}</h2>
            <div>
              {list.map((post) => (
                <InboxRow
                  key={post.revision_id}
                  post={post}
                  time={day !== "Earlier"}
                  open={() => open(post)}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
      {posts.length > shown && (
        <button
          type="button"
          className="button inbox-older"
          onClick={() => setShown(shown + SHOWN)}
        >
          Show older
        </button>
      )}
    </>
  );
}

const postedAt = (post: Post) =>
  post.at ?? post.published_at ?? post.effective_at;

/** "due 25 Dec", "due today, 17:00", "was due 22 Dec", or what is asked without a deadline. */
function dueWords(due?: string | null) {
  if (!due) return "needs a response";
  return `${Date.parse(due) < Date.now() ? "was due" : "due"} ${
    collegeDate(due) === collegeToday()
      ? `today, ${clockLabel(due)}`
      : new Date(due).toLocaleDateString("en-IN", {
          day: "numeric",
          month: "short",
          timeZone: ZONE,
        })
  }`;
}

function InboxRow({
  post,
  time,
  open,
}: {
  post: Post;
  time: boolean;
  open: () => void;
}) {
  const at = postedAt(post);
  // A message about a meeting is short: what happened to it.
  const from =
    (post.meeting_id && post.summary) ||
    (post.kind === "subject" && subjectNames(post)) ||
    POST_KINDS[post.kind as keyof typeof POST_KINDS];
  const due = post.todo ? dueWords(post.due) : "";
  const text = post.meeting_id ? "" : excerpt(post);
  return (
    <article className={`inbox-row${post.unread ? " unread" : ""}`}>
      <span
        className="inbox-art"
        style={{
          background: post.meeting_id ? MEETING_TILE : postTile(post.icon),
        }}
        aria-hidden="true"
      >
        {post.meeting_id ? (
          <PageDrawing view="meetings" />
        ) : (
          <PostArt name={post.icon} />
        )}
      </span>
      <div className="inbox-copy">
        <a
          className="post-title"
          href={inboxHref(post)}
          onClick={(event) => plainClick(event, open)}
        >
          {post.unread && <span className="visually-hidden">Unread: </span>}
          {post.title}
        </a>
        <p>
          {post.reminded_at && "Reminder · "}
          {from}
          {text && <span className="inbox-text"> · {text}</span>}
          {due && (
            <span className="inbox-due-inline">
              {" · "}
              <span>{due}</span>
            </span>
          )}
        </p>
        {post.reminder_note && (
          <p className="inbox-note">Note from staff: {post.reminder_note}</p>
        )}
      </div>
      <span className="inbox-due">{due}</span>
      <time dateTime={at}>{time ? clockLabel(at) : dayName(at, "date")}</time>
      <i aria-hidden="true" />
    </article>
  );
}
