"use client";
import { useEffect, useState, type MouseEvent, type ReactNode } from "react";
import {
  CalendarDays,
  CheckCircle2,
  FileText,
  LogIn,
  Megaphone,
  Users,
  Video,
} from "lucide-react";
import {
  api,
  dateLabel,
  POST_KINDS,
  type Post,
  type Session,
} from "../lib/api";
import {
  portalPaths,
  workspacePath,
  workspaceTypes,
} from "../lib/content-navigation";
import {
  addDays,
  clockLabel,
  collegeToday,
  dayLabel,
  ZONE,
  type ClassRow,
} from "../lib/documents";
import {
  dueLabel,
  homeSchema,
  plural,
  type Home,
  type HomeNotice,
  type HomeTask,
  type HomeWaiting,
  type RequestKind,
} from "../lib/reports";
import { LoadError, PageHeading } from "./interaction";
import { ClassItem } from "./my-schedule";
import { PolicyTiles } from "./policy-categories";
import { missingLine } from "./reports/overview";
import { addTimetablePath } from "./timetables";

type Navigate = (event: MouseEvent<HTMLAnchorElement>) => void;
const SHOWN = 5;

/** The time, moving on while the page stays open, so “Now” and “Next” stay right. */
export function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

/** Loads what this person sees, and again whenever they come back to the page. */
function useHome(signedIn: boolean) {
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!signedIn) return;
    let latest = 0;
    async function load() {
      const request = ++latest;
      try {
        const found = await api("overview", homeSchema);
        if (request !== latest) return;
        setHome(found);
        setError("");
      } catch (err) {
        if (request === latest)
          setError(err instanceof Error ? err.message : "Could not load.");
      }
    }
    function back() {
      if (document.visibilityState === "visible") void load();
    }
    void load();
    document.addEventListener("visibilitychange", back);
    return () => {
      latest = -1;
      document.removeEventListener("visibilitychange", back);
    };
  }, [signedIn, attempt]);
  return { home, error, retry: () => setAttempt((count) => count + 1) };
}

function greeting(now: number) {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit",
      hourCycle: "h23",
      timeZone: ZONE,
    }).format(now),
  );
  return hour < 12
    ? "Good morning"
    : hour < 17
      ? "Good afternoon"
      : "Good evening";
}

/** One line under the greeting: how much there is to do, and when the next class starts. */
function summary(home: Home, now: number) {
  if (home.student) {
    const { total, classes } = home.student;
    const next =
      classes.date === collegeToday()
        ? classes.sessions.find((s) => Date.parse(s.starts) > now)
        : undefined;
    return [
      total ? `${plural(total, "thing")} to do` : "Nothing left to do",
      ...(next ? [`next class at ${clockLabel(next.starts)}`] : []),
    ].join(" · ");
  }
  const { waiting, missing } = home.staff ?? {};
  return [
    ...(waiting
      ? [
          waiting.length
            ? `${plural(waiting.length, "thing")} waiting for you`
            : "Nothing waiting for you",
        ]
      : []),
    ...(missing?.length ? ["some students are missing important posts"] : []),
  ].join(" · ");
}

export function Overview({
  user,
  posts,
  categories,
  navigate,
  openPost,
  signIn,
}: {
  user: Session["user"];
  /** Public posts, newest first. They show even when the personal part cannot load. */
  posts: Post[];
  categories: Session["announcement_topics"];
  navigate: Navigate;
  openPost: (id: number) => void;
  signIn: () => void;
}) {
  const now = useNow();
  const signedIn = !!user && !user.must_change_password;
  const { home, error, retry } = useHome(signedIn);
  const current = signedIn ? home : null;
  const { student, staff } = current ?? {};
  const published = (kept: (post: Post) => boolean): HomeNotice[] =>
    posts
      .filter(kept)
      .slice(0, SHOWN)
      .map((post) => ({
        id: post.id,
        title: post.title,
        kind: post.kind as HomeNotice["kind"],
        audience: post.audience,
        at: post.published_at ?? post.effective_at,
        unopened: false,
      }));
  const line = current ? summary(current, now) : "";
  const latest = (
    <Notices
      rows={
        student?.notices ?? published((post) => !!user || post.kind !== "exam")
      }
      empty={
        student
          ? "Nothing has been sent to you yet."
          : "Nothing has been published yet."
      }
      more={
        student
          ? { href: portalPaths.inbox, label: "Open your inbox" }
          : { href: portalPaths.general, label: "All announcements" }
      }
      navigate={navigate}
      openPost={openPost}
    />
  );
  return (
    <div className="home">
      <PageHeading
        title={
          user
            ? `${greeting(now)}, ${user.name.split(" ")[0]}`
            : "Campus overview"
        }
        help={line || (!user && "The latest from your college.")}
        actions={
          <span className="date-chip">
            <CalendarDays size={16} aria-hidden="true" />
            {new Date(now).toLocaleDateString("en-IN", {
              weekday: "short",
              day: "numeric",
              month: "short",
              timeZone: ZONE,
            })}
          </span>
        }
      />
      {signedIn && error && <LoadError message={error} retry={retry} />}
      {signedIn && !current && !error && (
        <p role="status">Loading your overview…</p>
      )}
      {/* Read in this order on phones. Wide screens put the second column on the right. */}
      <div className="home-grid">
        <div className="home-column">
          {!user && latest}
          {student && (
            <ActionNeeded
              student={student}
              navigate={navigate}
              openPost={openPost}
            />
          )}
          {staff?.waiting && (
            <Waiting rows={staff.waiting} navigate={navigate} />
          )}
          {staff?.missing && (
            <Missing posts={staff.missing} navigate={navigate} />
          )}
        </div>
        <div className="home-column">
          {student && <Today student={student} now={now} navigate={navigate} />}
          {staff && staff.actions.length > 0 && (
            <QuickActions actions={staff.actions} navigate={navigate} />
          )}
          {staff && <CollegeToday today={staff.today} navigate={navigate} />}
          {!user && (
            <>
              <section className="panel home-sign-in">
                <h2>See what is yours</h2>
                <p>Sign in to see your classes, deadlines and forms.</p>
                <button
                  type="button"
                  className="button primary"
                  onClick={signIn}
                >
                  <LogIn size={17} aria-hidden="true" />
                  Sign in
                </button>
              </section>
              <Notices
                title="Exam notices"
                rows={published((post) => post.kind === "exam")}
                empty="No exam notices right now."
                more={{ href: portalPaths.exam, label: "All exam notices" }}
                navigate={navigate}
                openPost={openPost}
              />
            </>
          )}
        </div>
        {user && <div className="home-column">{latest}</div>}
      </div>
      {!user && categories.length > 0 && (
        <section aria-labelledby="home-policies">
          <h2 id="home-policies">Browse policies</h2>
          <PolicyTiles
            categories={categories}
            policies={posts.filter((post) => post.kind === "policy")}
            onNavigate={navigate}
          />
        </section>
      )}
    </div>
  );
}

function Section({
  id,
  title,
  note,
  children,
}: {
  id: string;
  title: string;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel home-section" aria-labelledby={`home-${id}`}>
      <div className="home-section-head">
        <h2 id={`home-${id}`}>{title}</h2>
        {note}
      </div>
      {children}
    </section>
  );
}

// --- students -----------------------------------------------------------------------------------

const TODO: Record<RequestKind, string> = {
  link: "Open the link",
  file: "Open the attached file",
  confirm: "Confirm that you read it",
  reply: "Reply to the question",
  form: "Fill in the form",
  poll: "Answer the poll",
};
const TASKS = {
  post: { button: "Open", href: (id: number) => `/?post=${id}` },
  form: { button: "Fill in", href: (id: number) => `/forms?version=${id}` },
  poll: { button: "Answer", href: (id: number) => `/polls?poll=${id}` },
} satisfies Record<
  HomeTask["type"],
  { button: string; href: (id: number) => string }
>;

function ActionNeeded({
  student,
  navigate,
  openPost,
}: {
  student: NonNullable<Home["student"]>;
  navigate: Navigate;
  openPost: (id: number) => void;
}) {
  const { more } = student;
  const rest = [
    { count: more.post, page: "in your inbox", href: portalPaths.inbox },
    {
      count: more.form,
      page: more.form === 1 ? "form" : "forms",
      href: portalPaths.forms,
    },
    {
      count: more.poll,
      page: more.poll === 1 ? "poll" : "polls",
      href: portalPaths.polls,
    },
  ].filter((item) => item.count > 0);
  return (
    <Section
      id="tasks"
      title="Action needed"
      note={
        student.total > 0 && (
          <span className="count-label">{student.total}</span>
        )
      }
    >
      {student.tasks.length ? (
        <ul className="home-list">
          {student.tasks.map((task) => {
            const { button, href } = TASKS[task.type];
            return (
              <li key={`${task.type}-${task.id}`}>
                <div className="home-row">
                  <strong>{task.title}</strong>
                  <span>{task.left.map((kind) => TODO[kind]).join(" · ")}</span>
                  {task.due && <Due at={task.due} />}
                </div>
                <a
                  className="button"
                  href={href(task.id)}
                  aria-label={`${button}: ${task.title}`}
                  onClick={(event) =>
                    task.type === "post"
                      ? openHere(event, () => openPost(task.id))
                      : navigate(event)
                  }
                >
                  {button}
                </a>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="home-done">
          <CheckCircle2 size={18} aria-hidden="true" />
          You’re up to date.
        </p>
      )}
      {rest.length > 0 && (
        <p className="home-more">
          {rest.map((item) => (
            <a key={item.href} href={item.href} onClick={navigate}>
              {item.count} more {item.page}
            </a>
          ))}
        </p>
      )}
    </Section>
  );
}

/** Follows a plain click inside the page, and leaves new-tab clicks to the browser. */
function openHere(event: MouseEvent<HTMLAnchorElement>, open: () => void) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  open();
}

function Due({ at }: { at: string }) {
  const label = dueLabel(at);
  return (
    <span className={Date.parse(at) < Date.now() ? "is-late" : ""}>
      {label.charAt(0).toUpperCase() + label.slice(1)}
    </span>
  );
}

function mark(session: ClassRow, next: ClassRow | undefined, now: number) {
  if (Date.parse(session.starts) <= now && now < Date.parse(session.ends))
    return <span className="badge green">Now</span>;
  return session === next ? <span className="badge">Next</span> : null;
}

function Today({
  student,
  now,
  navigate,
}: {
  student: NonNullable<Home["student"]>;
  now: number;
  navigate: Navigate;
}) {
  const { classes, seats, meetings } = student;
  const today = collegeToday();
  const later = classes.date !== null && classes.date !== today;
  const next = later
    ? undefined
    : classes.sessions.find((s) => Date.parse(s.starts) > now);
  return (
    <Section id="today" title="Today">
      {seats.map((seat) => (
        <div className="home-event" key={seat.starts + seat.exam}>
          <strong>
            Exam: room {seat.room} · {seat.position}
          </strong>
          <span>
            {seat.exam}, {clockLabel(seat.starts)}–{clockLabel(seat.ends)}
          </span>
        </div>
      ))}
      <MeetingRows meetings={meetings} navigate={navigate} />
      {later && <p className="muted">No more classes today.</p>}
      {classes.date ? (
        <>
          {later && (
            <h3>
              {classes.date === addDays(today, 1)
                ? "Tomorrow"
                : dayLabel(classes.sessions[0].starts)}
            </h3>
          )}
          <ul className="home-classes">
            {classes.sessions.map((session) => (
              <ClassItem
                key={session.id}
                session={session}
                note={mark(session, next, now)}
              />
            ))}
          </ul>
        </>
      ) : (
        <p className="muted">
          {classes.covered
            ? "You have no classes in the next two weeks."
            : "No timetable has been published for your batch yet."}
        </p>
      )}
      <p className="home-more">
        <a href={portalPaths.timetable} onClick={navigate}>
          See the full week
        </a>
      </p>
    </Section>
  );
}

function MeetingRows({
  meetings,
  navigate,
}: {
  meetings: { id: number; title: string; starts: string; audience: string }[];
  navigate: Navigate;
}) {
  return meetings.map((meeting) => (
    <div className="home-event" key={meeting.id}>
      <a
        href={`${portalPaths.meetings}?meeting=${meeting.id}`}
        onClick={navigate}
      >
        {meeting.title}
      </a>
      <span>
        Meeting at {clockLabel(meeting.starts)} · {meeting.audience}
      </span>
    </div>
  ));
}

// --- staff --------------------------------------------------------------------------------------

const KINDS = {
  ...POST_KINDS,
  seating: "Seating plan",
  form: "Form",
  email: "",
} satisfies Record<HomeWaiting["kind"], string>;
const STEPS = {
  finish: { label: "draft to finish", button: "Finish" },
  open: { label: "not published yet", button: "Open" },
  approve: { label: "needs your approval", button: "Review" },
  publish: { label: "ready to publish", button: "Publish" },
  check: { label: "to check and publish", button: "Check" },
  fix: { label: "could not be read", button: "Fix" },
  retry: { label: "", button: "See emails" },
} satisfies Record<HomeWaiting["step"], { label: string; button: string }>;

function waitingPath(row: HomeWaiting) {
  if (row.type === "email") return `${portalPaths.reports}?tab=delivery`;
  if (row.type === "seating")
    return `${portalPaths.roster}?tab=documents&plan=${row.id}`;
  if (row.type === "timetable")
    return `${workspacePath("timetable", "drafts")}?timetable=${row.id}`;
  const type =
    row.type === "form"
      ? "forms"
      : (workspaceTypes.find((item) => item.id === row.kind)?.id ?? "general");
  return `${workspacePath(type, "drafts")}?draft=${row.id}`;
}

function Waiting({
  rows,
  navigate,
}: {
  rows: HomeWaiting[];
  navigate: Navigate;
}) {
  const [all, setAll] = useState(false);
  return (
    <Section
      id="waiting"
      title="Waiting for you"
      note={
        rows.length > 0 && <span className="count-label">{rows.length}</span>
      }
    >
      {rows.length ? (
        <ul className="home-list">
          {(all ? rows : rows.slice(0, SHOWN)).map((row) => {
            const { label, button } = STEPS[row.step];
            const title =
              row.type === "email"
                ? `${plural(row.count, "email")} could not be sent`
                : row.title;
            return (
              <li key={`${row.type}-${row.id}`}>
                <div className="home-row">
                  <strong>{title}</strong>
                  <span>
                    {row.type === "email"
                      ? "Try sending again"
                      : `${KINDS[row.kind]}, ${label}`}
                  </span>
                  {row.detail && <span>{row.detail}</span>}
                </div>
                <a
                  className="button"
                  href={waitingPath(row)}
                  aria-label={`${button}: ${title}`}
                  onClick={navigate}
                >
                  {button}
                </a>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="home-done">
          <CheckCircle2 size={18} aria-hidden="true" />
          Nothing is waiting for you.
        </p>
      )}
      {rows.length > SHOWN && (
        <button
          type="button"
          className="text-button home-more"
          aria-expanded={all}
          onClick={() => setAll(!all)}
        >
          {all ? "Show fewer" : `See all ${rows.length}`}
        </button>
      )}
    </Section>
  );
}

function Missing({
  posts,
  navigate,
}: {
  posts: NonNullable<NonNullable<Home["staff"]>["missing"]>;
  navigate: Navigate;
}) {
  return (
    <Section id="missing" title="Students are missing">
      {posts.length ? (
        <ul className="home-list">
          {posts.map((post) => (
            <li key={post.id}>
              <div className="home-row">
                <strong>{post.title}</strong>
                <span>{missingLine(post)}</span>
                {post.deadline && post.asks && <Due at={post.deadline} />}
              </div>
              <a
                className="button"
                href={`${portalPaths.reports}?tab=posts&notice=${post.id}`}
                aria-label={`See who: ${post.title}`}
                onClick={navigate}
              >
                See who
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="home-done">
          <CheckCircle2 size={18} aria-hidden="true" />
          Nobody is missing an important post.
        </p>
      )}
      <p className="home-more">
        <a href={portalPaths.reports} onClick={navigate}>
          Open reports
        </a>
      </p>
    </Section>
  );
}

const ACTIONS = {
  announcement: {
    label: "New announcement",
    icon: Megaphone,
    href: () => `${workspacePath("general", "drafts")}?compose=new`,
  },
  form: { label: "New form", icon: FileText, href: () => portalPaths.builder },
  timetable: {
    label: "Add timetable",
    icon: CalendarDays,
    href: () => addTimetablePath(),
  },
  batches: {
    label: "Manage batches",
    icon: Users,
    href: () => `${portalPaths.roster}?tab=batches`,
  },
  meeting: {
    label: "Share a meeting",
    icon: Video,
    href: () => `${portalPaths.meetings}?new=1`,
  },
};

function QuickActions({
  actions,
  navigate,
}: {
  actions: NonNullable<Home["staff"]>["actions"];
  navigate: Navigate;
}) {
  return (
    <Section id="actions" title="Quick actions">
      <div className="home-actions">
        {actions.map((name) => {
          const { label, icon: Icon, href } = ACTIONS[name];
          return (
            <a key={name} className="button" href={href()} onClick={navigate}>
              <Icon size={17} aria-hidden="true" />
              {label}
            </a>
          );
        })}
      </div>
    </Section>
  );
}

function CollegeToday({
  today,
  navigate,
}: {
  today: NonNullable<Home["staff"]>["today"];
  navigate: Navigate;
}) {
  const without = today.missing.reduce(
    (count, year) => count + year.batches.length,
    0,
  );
  return (
    <Section id="college" title="Today at college">
      <MeetingRows meetings={today.meetings} navigate={navigate} />
      {(
        [
          ["Now", today.now],
          ["Next", today.next],
        ] as const
      ).map(
        ([title, sessions]) =>
          sessions.length > 0 && (
            <div key={title}>
              <h3>{title}</h3>
              <ul className="home-classes">
                {sessions.slice(0, SHOWN).map((session) => (
                  <ClassItem
                    key={session.id}
                    session={session}
                    note={
                      <span className="muted">
                        {session.audience.join(", ")}
                      </span>
                    }
                  />
                ))}
              </ul>
              {sessions.length > SHOWN && (
                <p className="muted">
                  And {plural(sessions.length - SHOWN, "more class", "more")}
                </p>
              )}
            </div>
          ),
      )}
      {!today.now.length && !today.next.length && (
        <p className="muted">
          {today.classes ? "No more classes today." : "No classes today."}
        </p>
      )}
      {without > 0 && (
        <p className="home-note">
          {plural(without, "batch has", "batches have")} no timetable for today:{" "}
          {today.missing
            .map((year) => `Year ${year.year} ${year.batches.join(", ")}`)
            .join("; ")}
        </p>
      )}
      <p className="home-more">
        <a href={`${portalPaths.timetable}?view=college`} onClick={navigate}>
          See the whole day
        </a>
      </p>
    </Section>
  );
}

// --- everyone -----------------------------------------------------------------------------------

function Notices({
  title = "Latest notices",
  rows,
  empty,
  more,
  navigate,
  openPost,
}: {
  title?: string;
  rows: HomeNotice[];
  empty: string;
  more: { href: string; label: string };
  navigate: Navigate;
  openPost: (id: number) => void;
}) {
  return (
    <Section id={title.split(" ")[0].toLowerCase()} title={title}>
      {rows.length ? (
        <ul className="home-list">
          {rows.map((row) => (
            <li key={row.id}>
              <div className="home-row">
                <a
                  href={`/?post=${row.id}`}
                  onClick={(event) => openHere(event, () => openPost(row.id))}
                >
                  {row.title}
                </a>
                <span>
                  {KINDS[row.kind]} · {dateLabel(row.at)} · {row.audience}
                </span>
              </div>
              {row.unopened && <span className="badge">New</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">{empty}</p>
      )}
      <p className="home-more">
        <a href={more.href} onClick={navigate}>
          {more.label}
        </a>
      </p>
    </Section>
  );
}
