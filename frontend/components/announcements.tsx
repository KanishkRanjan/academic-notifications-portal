import { Fragment, type ReactNode } from "react";
import { Check, Clock, Search } from "lucide-react";
import {
  dateLabel,
  POST_KINDS,
  type Post,
  type PostIconName,
} from "../lib/api";
import { plainClick, updatePortalParams } from "../lib/portal-location";
import { opening, postedAt } from "../lib/post-text";
import { portalPaths } from "../lib/content-navigation";
import { addDays, collegeDate, collegeToday, ZONE } from "../lib/documents";
import { moment } from "../lib/reports";
import { FirstItem, PlainRow, restTitle } from "./first-item";
import { usePage } from "./interaction";
import { PostArt, postTile } from "./post-art";
import { PostIcon } from "./post-icon";
import { subjectNames } from "./subject-updates";

/** The most items above the list. "See all" opens every one of them. */
const SHOWN = 3;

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

/** One or two lines about a post: its summary, or the start of its message. */
export function excerpt(post: Post) {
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
  const day = collegeDate(value);
  const today = collegeToday();
  if (day === today) return "Today";
  if (day === addDays(today, -1)) return "Yesterday";
  return new Date(value).toLocaleDateString("en-IN", {
    weekday: length === "date" ? undefined : length,
    day: "numeric",
    month: length === "long" ? "long" : "short",
    ...(day.slice(0, 4) !== today.slice(0, 4) && { year: "numeric" }),
    timeZone: ZONE,
  });
}

/** A day inside a sentence: "5 Dec", or "yesterday". */
export const dayInText = (value: string) =>
  dayName(value, "date").replace(/^[TY]/, (letter) => letter.toLowerCase());

export function Due({ at, closes }: { at: string; closes?: boolean }) {
  const late = Date.parse(at) < Date.now();
  return (
    <span className="announcement-due">
      <Clock size={15} aria-hidden="true" />
      <span>
        {closes ? (late ? "Closed" : "Closes") : late ? "Was due" : "Due"}{" "}
        <time dateTime={at}>{moment(at)}</time>
      </span>
    </span>
  );
}

/** The most urgent item large, then up to two more as rows, with "See all" when there are others. */
export function Waiting({
  first,
  rest,
  compact = false,
}: {
  compact?: boolean;
  first: ReactNode;
  rest: ReactNode[];
}) {
  const more = rest.length >= SHOWN;
  return (
    <section className="first-list" aria-label="Needs your response">
      {first}
      {rest.length > 0 && (
        <div>
          {(!compact || more) && (
            <div className="first-more">
              <h2>{more ? "Then these" : restTitle(rest.length)}</h2>
              {more && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => {
                    updatePortalParams({ type: "todo" });
                    window.scrollTo(0, 0);
                  }}
                >
                  See all {rest.length + 1}
                </button>
              )}
            </div>
          )}
          {rest.slice(0, SHOWN - 1)}
        </div>
      )}
    </section>
  );
}

/**
 * What this student still has to answer, soonest first: the first one large, then up to two rows.
 * With `all` it is every one of them, as rows like the page's own list. Policies take their
 * drawing and colour from their category, which that page gives with `look`.
 */
export function NeedsResponse({
  posts,
  all = false,
  look,
  open,
}: {
  posts: Post[];
  all?: boolean;
  look?: (post: Post) => { name: string; tile: string; art: ReactNode };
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
  const [first, ...rest] = posts;
  const shown = look?.(first);
  const about = (post: Post) => look?.(post).name || subjectNames(post);
  const due = (post: Post) =>
    post.due && !look ? (
      <Due at={post.due} />
    ) : (
      <span className={look ? "policy-due" : undefined}>
        {post.due ? (
          <>
            {Date.parse(post.due) < Date.now()
              ? "Was due"
              : nextStep(post) === "Read and confirm"
                ? "Confirm by"
                : "Due"}{" "}
            <time dateTime={post.due}>{dateLabel(post.due)}</time>
          </>
        ) : (
          "No deadline"
        )}
      </span>
    );
  return (
    <Waiting
      compact={!!look}
      first={
        <FirstItem
          art={shown?.art ?? <PostArt name={first.icon} />}
          tile={shown?.tile ?? postTile(first.icon)}
          label={
            !look && rest.length
              ? "Respond to this first"
              : "Needs your response"
          }
          title={first.title}
          detail={look ? undefined : excerpt(first)}
          facts={
            <>
              {!look && about(first) && <span>{about(first)}</span>}
              {due(first)}
            </>
          }
          action={nextStep(first)}
          href={hrefOf(first, !!look)}
          open={() => open(first)}
        />
      }
      rest={rest.map((post) => (
        <PlainRow
          key={post.revision_id}
          title={post.title}
          detail={about(post) || nextStep(post)}
          state={due(post)}
          href={hrefOf(post, !!look)}
          open={() => open(post)}
        />
      ))}
    />
  );
}

/** The buttons beside the heading of a list. Two of them, "All" and one more, would change nothing. */
export function KindButtons({
  kinds,
  selected,
}: {
  kinds: { type: string; label: string }[];
  selected: string;
}) {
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

/** Rows under the day they were posted, or one plain list when they are sorted another way. */
export function DayList<T>({
  items,
  byDay,
  posted,
  row,
  nothing,
  className = "",
  linked,
}: {
  items: T[];
  byDay: boolean;
  posted: (item: T) => string;
  row: (item: T) => ReactNode;
  /** What this page lists, for when a search finds none of it. */
  nothing: string;
  className?: string;
  /** A row that has to be on the page, because a link leads to it. */
  linked?: (item: T) => boolean;
}) {
  const page = usePage(
    items,
    nothing,
    linked ? items.findIndex(linked) + 1 : undefined,
  );
  return (
    <div className={`announcement-list${className}`}>
      {page.rows.map((item, index) => {
        const day = dateLabel(posted(item));
        const newDay =
          byDay && (!index || day !== dateLabel(posted(items[index - 1])));
        return (
          <Fragment key={index}>
            {newDay && <h3 className="notice-day">{dayName(posted(item))}</h3>}
            {row(item)}
          </Fragment>
        );
      })}
      {page.more}
      {!items.length && (
        <div className="empty">
          <Search size={28} aria-hidden="true" />
          <h3>No {nothing} found</h3>
          <p>Change the search or clear a filter to see more {nothing}.</p>
        </div>
      )}
    </div>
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
  return <KindButtons kinds={kinds} selected={selected} />;
}

/** One line of a list: the icon, the title with a line about it, and what matters most on the right. */
export function ListRow({
  id,
  className = "",
  icon,
  posted,
  title,
  href,
  open,
  excerpt,
  details,
  status,
}: {
  id?: string;
  className?: string;
  icon: PostIconName;
  posted: string;
  title: string;
  href: string;
  open: () => void;
  excerpt: string;
  details: ReactNode[];
  status: ReactNode;
}) {
  return (
    <article id={id} className={`announcement-row${className}`}>
      <PostIcon name={icon} />
      <time className="announcement-when phone-only" dateTime={posted}>
        {dayName(posted, "short")}
      </time>
      <div className="announcement-copy">
        <a
          className="post-title"
          href={href}
          onClick={(event) => plainClick(event, open)}
        >
          {title}
        </a>
        <p className="announcement-excerpt">{excerpt}</p>
        {details.length > 0 && (
          <p className="announcement-details">{details}</p>
        )}
      </div>
      <div className="announcement-status">{status}</div>
    </article>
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
  const posted = postedAt(post);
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
    <ListRow
      id={`notice-${post.revision_id}`}
      className={`${subject ? " with-subject" : ""}${onExams ? " with-date" : ""}${highlighted ? " highlighted" : ""}`}
      icon={post.icon}
      posted={posted}
      title={post.title}
      href={onExams ? `${portalPaths.exam}?post=${post.id}` : hrefOf(post)}
      open={open}
      excerpt={excerpt(post)}
      details={details}
      status={
        <>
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
        </>
      }
    />
  );
}
