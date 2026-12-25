import type { ReactNode } from "react";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { capital, type Post } from "../lib/api";
import { inboxHref, portalPaths } from "../lib/content-navigation";
import {
  clockLabel,
  collegeDate,
  collegeToday,
  roomLabel,
  ZONE,
} from "../lib/documents";
import {
  plainClick,
  returnToPortalList,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import {
  dueLabel,
  moment,
  plural,
  type Home,
  type HomeTask,
  type RequestKind,
} from "../lib/reports";
import { dayName } from "./announcements";
import { FirstItem, PlainRow } from "./first-item";
import { LoadError, PageHeading } from "./interaction";
import { span } from "./meetings";
import { ExamArt, PostArt, postTile } from "./post-art";
import { PostIcon } from "./post-icon";
import { ClassArt, PageDrawing } from "./signed-out";
import { subjectNames } from "./subject-updates";

type Student = NonNullable<Home["student"]>;
/** Opens another page of the portal. */
type Go = (href: string) => void;

const TASKS = 5;
const POSTS = 4;
const COMING = 3;
const DAY = 86_400_000;
/** Meetings have no end time, so one stays on the page for an hour. */
const MEETING = 3_600_000;

const part = (value: string, options: Intl.DateTimeFormatOptions) =>
  new Date(value).toLocaleDateString("en-IN", { ...options, timeZone: ZONE });
const daysAway = (value: string) =>
  Math.round(
    (Date.parse(collegeDate(value)) - Date.parse(collegeToday())) / DAY,
  );

// --- where to be --------------------------------------------------------------------------------

type Entry = {
  key: string;
  type: "class" | "exam" | "meeting";
  name: string;
  kind: string;
  starts: string;
  ends?: string;
  place: string;
  seat?: string;
  href: string;
};

/** Every class, exam and meeting that is not over, soonest first. */
function entries({ classes, seats, meetings }: Student, now: number): Entry[] {
  const found: Entry[] = [
    ...classes.sessions.map((session) => ({
      key: `class-${session.id}`,
      type: "class" as const,
      name: session.subject || session.kind || "Class",
      kind: (session.subject && session.kind) || "Class",
      starts: session.starts,
      ends: session.ends,
      place: roomLabel(session.rooms),
      href: portalPaths.timetable,
    })),
    ...seats.map((seat) => ({
      key: `exam-${seat.starts}-${seat.exam}`,
      type: "exam" as const,
      name: seat.exam,
      kind: "Exam",
      starts: seat.starts,
      ends: seat.ends,
      place: roomLabel([seat.room]),
      seat: seat.position,
      href: portalPaths.exam,
    })),
    ...meetings.map((meeting) => ({
      key: `meeting-${meeting.id}`,
      type: "meeting" as const,
      name: meeting.title,
      kind: "Meeting",
      starts: meeting.starts,
      ends: meeting.minutes
        ? new Date(
            Date.parse(meeting.starts) + meeting.minutes * 60_000,
          ).toISOString()
        : undefined,
      place: "Google Meet",
      href: `${portalPaths.meetings}?meeting=${meeting.id}`,
    })),
  ];
  return found
    .filter(({ starts, ends }) =>
      ends ? Date.parse(ends) > now : Date.parse(starts) + MEETING > now,
    )
    .sort((a, b) => Date.parse(a.starts) - Date.parse(b.starts));
}

/** "Sat 26 Dec" */
const shortDate = (value: string) =>
  part(value, { weekday: "short", day: "numeric", month: "short" }).replace(
    ",",
    "",
  );

/** How soon it is: "On now, until 12:00", "Next class, in 10 minutes" or "Next class, Mon 28 Dec". */
function soon({ type, starts, ends }: Entry, now: number) {
  const left = Date.parse(starts) - now;
  if (left <= 0) return ends ? `On now, until ${clockLabel(ends)}` : "On now";
  return `Next ${type}, ${
    daysAway(starts) > 0
      ? shortDate(starts)
      : left < 60_000
        ? "starting now"
        : `in ${span(left)}`
  }`;
}

const time = ({ starts, ends }: Entry) =>
  `${clockLabel(starts)}${ends ? `–${clockLabel(ends)}` : ""}`;

/** The next place to be, large. On a phone it has a drawing and reaches both edges. */
function Next({ entry, now, go }: { entry: Entry; now: number; go: Go }) {
  return (
    <a
      className={`next-up ${entry.type}`}
      href={entry.href}
      onClick={(event) => plainClick(event, () => go(entry.href))}
    >
      <span>{soon(entry, now)}</span>
      <strong>{entry.name}</strong>
      <span>
        {entry.kind}, <span className="when">{time(entry)}</span>
        {entry.seat && <span className="next-seat">{entry.seat}</span>}
      </span>
      <b>{entry.place}</b>
      <EntryArt type={entry.type} />
    </a>
  );
}

/** Today is a holiday. It stands where the next class would be. */
function HolidayToday({ name, go }: { name: string; go: Go }) {
  return (
    <a
      className="next-up holiday"
      href={portalPaths.timetable}
      onClick={(event) => plainClick(event, () => go(portalPaths.timetable))}
    >
      <span>No classes today</span>
      <strong>{name}</strong>
      <PostArt name="holiday" />
    </a>
  );
}

function EntryArt({ type }: { type: Entry["type"] }) {
  if (type === "exam") return <ExamArt />;
  return type === "class" ? <ClassArt /> : <PageDrawing view="meetings" />;
}

function Today({
  list,
  covered,
  holiday,
  now,
  go,
}: {
  list: Entry[];
  covered: boolean;
  holiday: string | null;
  now: number;
  go: Go;
}) {
  const today = list.filter((entry) => daysAway(entry.starts) <= 0);
  const next = today[0] ?? list.find((entry) => entry.type === "class");
  return (
    <section aria-labelledby="home-today">
      <Head id="home-today" title="Today">
        <PageLink href={portalPaths.timetable} go={go}>
          Class card
        </PageLink>
      </Head>
      {next && !today.length && !holiday && (
        <p className="nothing-today">Nothing more today.</p>
      )}
      {holiday ? (
        <HolidayToday name={holiday} go={go} />
      ) : next ? (
        <Next entry={next} now={now} go={go} />
      ) : (
        <p className="nothing-today">{noClasses(covered)}</p>
      )}
      <ul className="day-rows">
        {today.slice(holiday ? 0 : 1).map((entry) => (
          <li key={entry.key} className={entry.type}>
            <time dateTime={entry.starts}>{clockLabel(entry.starts)}</time>
            <i aria-hidden="true" />
            <div>
              <PageLink className="post-title" href={entry.href} go={go}>
                {entry.name}
              </PageLink>
              <p>
                {entry.kind}
                {entry.seat && (
                  <>
                    , <span className="seat">{entry.seat}</span>
                  </>
                )}
              </p>
            </div>
            <strong>{entry.place}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

const noClasses = (covered: boolean) =>
  covered
    ? "You have no classes in the next two weeks."
    : "No timetable has been published for your batch yet.";

function ComingUp({ list, go }: { list: Entry[]; go: Go }) {
  const later = list
    .filter((entry) => entry.type !== "class" && daysAway(entry.starts) > 0)
    .slice(0, COMING);
  if (!later.length) return null;
  return (
    <section aria-labelledby="home-coming">
      <Head id="home-coming" title="Coming up" />
      <ul className="coming-rows">
        {later.map((entry) => (
          <li key={entry.key}>
            <time className="exam-date" dateTime={entry.starts}>
              <strong>{part(entry.starts, { day: "numeric" })}</strong>{" "}
              {part(entry.starts, { month: "short" })}
            </time>
            <div>
              <PageLink className="post-title" href={entry.href} go={go}>
                {entry.name}
              </PageLink>
              <p>
                {entry.kind}, {part(entry.starts, { weekday: "short" })}{" "}
                {clockLabel(entry.starts)}
                {entry.type === "exam" && `, ${entry.place}`}
              </p>
            </div>
            <span>In {plural(daysAway(entry.starts), "day")}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

// --- what waits for an answer -------------------------------------------------------------------

const TODO: Record<RequestKind, string> = {
  link: "Open the link",
  file: "Open the attached file",
  confirm: "Confirm that you read it",
  reply: "Reply to the question",
  form: "Fill in the form",
  poll: "Answer the poll",
};
const BUTTONS = { post: "Open", form: "Fill in", poll: "Vote" };
const taskHref = ({ type, id }: HomeTask) =>
  type === "post"
    ? `/?post=${id}`
    : type === "form"
      ? `${portalPaths.forms}?version=${id}`
      : `${portalPaths.polls}?poll=${id}`;
const asks = (task: HomeTask) => task.left.map((kind) => TODO[kind]).join(", ");
const due = (task: HomeTask) =>
  !task.due ? (
    <span>No deadline</span>
  ) : Date.parse(task.due) < Date.now() ? (
    <span className="is-late">{dueLabel(task.due)}</span>
  ) : (
    <span>Due {moment(task.due)}</span>
  );
const lateCount = (tasks: HomeTask[], now: number) =>
  tasks.filter((task) => task.due && Date.parse(task.due) < now).length;

type OpenTask = (task: HomeTask) => void;

function TaskRow({ task, open }: { task: HomeTask; open: OpenTask }) {
  return (
    <PlainRow
      title={task.title}
      detail={asks(task)}
      state={due(task)}
      href={taskHref(task)}
      open={() => open(task)}
    />
  );
}

function seeAll() {
  updatePortalParams({ show: "waiting" }, false, 1);
  window.scrollTo(0, 0);
}

function NeedsYou({ tasks, open }: { tasks: HomeTask[]; open: OpenTask }) {
  const [first, ...rest] = tasks;
  return (
    <section className="needs-you" aria-labelledby="home-needs">
      <Head id="home-needs" title="Needs your response">
        {tasks.length > TASKS && (
          <button type="button" className="text-button" onClick={seeAll}>
            See all {tasks.length}
          </button>
        )}
      </Head>
      {first ? (
        <>
          <FirstItem
            art={
              first.type === "poll" ? (
                <PageDrawing view="polls" />
              ) : (
                <PostArt name={first.icon} />
              )
            }
            tile={postTile(first.icon)}
            label={asks(first)}
            title={first.title}
            facts={due(first)}
            action={BUTTONS[first.type]}
            href={taskHref(first)}
            open={() => open(first)}
          />
          {rest.slice(0, TASKS - 1).map((task) => (
            <TaskRow key={`${task.type}-${task.id}`} task={task} open={open} />
          ))}
        </>
      ) : (
        <div className="up-to-date">
          <PostArt name="form" />
          <div>
            <h3>You’re up to date</h3>
            <p>Nothing needs your response.</p>
          </div>
        </div>
      )}
    </section>
  );
}

function AllWaiting({ tasks, open }: { tasks: HomeTask[]; open: OpenTask }) {
  return (
    <>
      <button
        type="button"
        className="text-button back-to-list"
        onClick={() => returnToPortalList("/")}
      >
        <ArrowLeft size={16} aria-hidden="true" /> Overview
      </button>
      <PageHeading
        title="Needs your response"
        help={
          tasks.length
            ? `${plural(tasks.length, "thing")}, soonest deadline first`
            : "You have answered everything."
        }
      />
      <div className="first-list">
        <section aria-label="Needs your response">
          {tasks.map((task) => (
            <TaskRow key={`${task.type}-${task.id}`} task={task} open={open} />
          ))}
        </section>
      </div>
    </>
  );
}

// --- what is new --------------------------------------------------------------------------------

function NewForYou({
  posts,
  go,
  openPost,
}: {
  posts: Post[];
  go: Go;
  openPost: (id: number) => void;
}) {
  if (!posts.length) return null;
  return (
    <section aria-labelledby="home-new">
      <Head id="home-new" title="New for you">
        <PageLink href={portalPaths.inbox} go={go}>
          Open your inbox
        </PageLink>
      </Head>
      <ul className="new-rows">
        {posts.slice(0, POSTS).map((post) => {
          const at = post.at ?? post.published_at ?? post.effective_at;
          return (
            <li key={post.revision_id}>
              <PostIcon name={post.icon} />
              <div>
                <a
                  className="post-title"
                  href={post.meeting_id ? inboxHref(post) : `/?post=${post.id}`}
                  onClick={(event) =>
                    plainClick(event, () =>
                      post.meeting_id ? go(inboxHref(post)) : openPost(post.id),
                    )
                  }
                >
                  {post.unread && (
                    <span className="visually-hidden">Unread: </span>
                  )}
                  {post.title}
                  {post.unread && <i aria-hidden="true" />}
                </a>
                <p>
                  {post.meeting_id
                    ? post.summary
                    : (post.kind === "subject" && subjectNames(post)) ||
                      post.audience}
                </p>
              </div>
              <time dateTime={at}>{dayName(at, "date")}</time>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// --- the page -----------------------------------------------------------------------------------

function Head({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="part-head">
      <h2 id={id}>{title}</h2>
      {children}
    </div>
  );
}

function PageLink({
  className = "text-button",
  href,
  go,
  children,
}: {
  className?: string;
  href: string;
  go: Go;
  children: ReactNode;
}) {
  return (
    <a
      className={className}
      href={href}
      onClick={(event) => plainClick(event, () => go(href))}
    >
      {children}
    </a>
  );
}

/** One line of the phone page: a drawing, what it is about, and a detail. It opens its page. */
function GlanceLine({
  art,
  label,
  value,
  detail,
  href,
  open,
}: {
  art: ReactNode;
  label: string;
  value: string;
  detail: ReactNode;
  href: string;
  open: () => void;
}) {
  return (
    <a
      className="glance-line"
      href={href}
      onClick={(event) => plainClick(event, open)}
    >
      {art}
      <span>
        <span>{label}</span>
        <strong>{value}</strong>
        <span>{detail}</span>
      </span>
      <ChevronRight size={20} aria-hidden="true" />
    </a>
  );
}

/** The phone page, on one screen: where to be next, then a line for each other thing. */
function Glance({
  list,
  covered,
  holiday,
  tasks,
  inbox,
  now,
  go,
}: {
  list: Entry[];
  covered: boolean;
  holiday: string | null;
  tasks: HomeTask[];
  inbox: Post[] | null;
  now: number;
  go: Go;
}) {
  const [next, ...others] = list;
  // A holiday takes the place of the next class, so everything else comes after it.
  const rest = holiday ? list : others;
  const isToday = (entry: Entry) => daysAway(entry.starts) <= 0;
  // An exam is never left out, also when classes and meetings come before it.
  const then =
    (holiday && rest.find(isToday)) ||
    (rest.find((entry) => entry.type === "exam") ?? rest[0]);
  const thenToday = then && isToday(then);
  const late = lateCount(tasks, now);
  const unread = inbox?.filter((post) => post.unread) ?? [];
  return (
    <div className="glance">
      {holiday ? (
        <HolidayToday name={holiday} go={go} />
      ) : next ? (
        <Next entry={next} now={now} go={go} />
      ) : (
        <p className="nothing-today">{noClasses(covered)}</p>
      )}
      {then && (
        <GlanceLine
          art={<EntryArt type={then.type} />}
          label={
            thenToday
              ? `${capital(then.type)} today, ${clockLabel(then.starts)}`
              : `Next ${then.type}`
          }
          value={then.name}
          detail={
            thenToday
              ? [then.place, then.seat].filter(Boolean).join(", ")
              : `${shortDate(then.starts)}, ${clockLabel(then.starts)}`
          }
          href={then.href}
          open={() => go(then.href)}
        />
      )}
      <GlanceLine
        art={<PostArt name="form" />}
        label="Needs your response"
        value={tasks.length ? plural(tasks.length, "thing") : "Nothing now"}
        detail={
          tasks.length ? (
            <>
              {late > 0 && (
                <em>
                  {late} {late === 1 ? "is" : "are"} late.{" "}
                </em>
              )}
              First: {tasks[0].title}
            </>
          ) : (
            "You’re up to date"
          )
        }
        href="/?show=waiting"
        open={seeAll}
      />
      {inbox && (
        <GlanceLine
          art={<PageDrawing view="inbox" />}
          label="Your inbox"
          value={unread.length ? `${unread.length} unread` : "Nothing new"}
          detail={
            unread.length ? `Newest: ${unread[0].title}` : "You’ve read it all"
          }
          href={portalPaths.inbox}
          open={() => go(portalPaths.inbox)}
        />
      )}
    </div>
  );
}

/** A student's overview: what waits for them, where to be next, and what is new. */
export function StudentOverview({
  title,
  student,
  error,
  retry,
  inbox,
  now,
  go: open,
  openPost,
}: {
  title: string;
  student: Student | null;
  error: string;
  retry: () => void;
  /** Everything sent to them, newest first, or null while it could not be read. */
  inbox: Post[] | null;
  now: number;
  go: Go;
  openPost: (id: number) => void;
}) {
  const { params } = usePortalLocation();
  // The other page starts at its top, also when this one was scrolled.
  const go: Go = (href) => {
    open(href);
    window.scrollTo(0, 0);
  };
  const openTask: OpenTask = (task) =>
    task.type === "post" ? openPost(task.id) : go(taskHref(task));
  const state = error ? (
    <LoadError message={error} retry={retry} />
  ) : (
    !student && <p role="status">Loading your overview…</p>
  );
  if (student && params.get("show") === "waiting")
    return (
      <>
        {state}
        <AllWaiting tasks={student.tasks} open={openTask} />
      </>
    );
  const list = student ? entries(student, now) : [];
  const asked = new Set(
    student?.tasks.filter(({ type }) => type === "post").map(({ id }) => id),
  );
  return (
    <>
      <PageHeading
        title={title}
        help={new Date(now).toLocaleDateString("en-IN", {
          weekday: "long",
          day: "numeric",
          month: "long",
          timeZone: ZONE,
        })}
      />
      {state}
      {student && (
        <>
          <Glance
            list={list}
            covered={student.classes.covered}
            holiday={student.classes.holiday}
            tasks={student.tasks}
            inbox={inbox}
            now={now}
            go={go}
          />
          <div className="student-home">
            <div>
              <NeedsYou tasks={student.tasks} open={openTask} />
              {/* A post that needs an answer is above, so it is not shown twice. */}
              <NewForYou
                posts={(inbox ?? []).filter((post) => !asked.has(post.id))}
                go={go}
                openPost={openPost}
              />
            </div>
            <div>
              <Today
                list={list}
                covered={student.classes.covered}
                holiday={student.classes.holiday}
                now={now}
                go={go}
              />
              <ComingUp list={list} go={go} />
            </div>
          </div>
        </>
      )}
    </>
  );
}
