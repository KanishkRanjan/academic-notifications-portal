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
  addTimetablePath,
  portalPaths,
  workspacePath,
  workspaceTypes,
} from "../lib/content-navigation";
import { clockLabel, collegeDate, ZONE } from "../lib/documents";
import { postedAt } from "../lib/post-text";
import {
  dueLabel,
  homeSchema,
  missingLine,
  plural,
  type Home,
  type HomeWaiting,
} from "../lib/reports";
import { plainClick } from "../lib/portal-location";
import { visited } from "../lib/visited";
import { LoadError, PageHeading, useNow } from "./interaction";
import { ClassItem } from "./my-schedule";
import { PolicyTiles } from "./policy-categories";
import { StudentOverview } from "./student-overview";

type Navigate = (event: MouseEvent<HTMLAnchorElement>) => void;
type Staff = NonNullable<Home["staff"]>;
const SHOWN = 5;

/** Loads what this person sees, and again whenever they come back to the page or a new day begins. */
function useHome(signedIn: boolean, day: string) {
  const [home, setHome] = useState<Home | null>(() =>
    signedIn ? visited("overview", homeSchema) : null,
  );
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
  }, [signedIn, attempt, day]);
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

/** One line under the greeting: how much waits for this person. */
function summary({ waiting, missing }: Staff) {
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
  inbox,
  categories,
  navigate,
  go,
  openPost,
  signIn,
}: {
  user: Session["user"];
  /** Public posts, newest first. They show even when the personal part cannot load. */
  posts: Post[];
  /** What was sent to this person, or null while it could not be read. */
  inbox: Post[] | null;
  categories: Session["announcement_topics"];
  navigate: Navigate;
  go: (href: string) => void;
  openPost: (id: number) => void;
  signIn: () => void;
}) {
  const now = useNow();
  const signedIn = !!user && !user.must_change_password;
  const { home, error, retry } = useHome(signedIn, collegeDate(new Date(now)));
  const current = signedIn ? home : null;
  const title = user
    ? `${greeting(now)}, ${user.name.split(" ")[0]}`
    : "Campus overview";
  if (signedIn && user.category === "student")
    return (
      <StudentOverview
        title={title}
        student={current?.student ?? null}
        error={error}
        retry={retry}
        inbox={inbox}
        now={now}
        go={go}
        openPost={openPost}
      />
    );
  const staff = current?.staff;
  const published = (kept: (post: Post) => boolean) =>
    posts.filter(kept).slice(0, SHOWN);
  const latest = (
    <Notices
      rows={published((post) => !!user || post.kind !== "exam")}
      empty="Nothing has been published yet."
      more={{ href: portalPaths.general, label: "All announcements" }}
      navigate={navigate}
      openPost={openPost}
    />
  );
  return (
    <div className="home">
      <PageHeading
        title={title}
        help={staff ? summary(staff) : !user && "The latest from your college."}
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
          {staff?.waiting && (
            <Waiting rows={staff.waiting} navigate={navigate} />
          )}
          {staff?.missing && (
            <Missing posts={staff.missing} navigate={navigate} />
          )}
        </div>
        <div className="home-column">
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

// --- staff --------------------------------------------------------------------------------------

function Due({ at }: { at: string }) {
  const label = dueLabel(at);
  return (
    <span className={Date.parse(at) < Date.now() ? "is-late" : ""}>
      {label.charAt(0).toUpperCase() + label.slice(1)}
    </span>
  );
}

function MeetingRows({
  meetings,
  navigate,
}: {
  meetings: Staff["today"]["meetings"];
  navigate: Navigate;
}) {
  // The calls of a divided meeting are one meeting, and its page lists them.
  const first = meetings.filter(
    ({ group }, index) =>
      !group || meetings.findIndex((other) => other.group === group) === index,
  );
  const calls = ({ group }: (typeof meetings)[number]) =>
    group ? meetings.filter((other) => other.group === group).length : 1;
  return first.map((meeting) => (
    <div className="home-event" key={meeting.id}>
      <a
        href={`${portalPaths.meetings}?meeting=${meeting.id}`}
        onClick={navigate}
      >
        {meeting.title}
      </a>
      <span>
        Meeting at {clockLabel(meeting.starts)} ·{" "}
        {calls(meeting) > 1 ? plural(calls(meeting), "call") : meeting.audience}
      </span>
    </div>
  ));
}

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
    label: "Create a meeting",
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
          {today.holiday
            ? `${today.holiday}, no classes today.`
            : today.classes
              ? "No more classes today."
              : "No classes today."}
        </p>
      )}
      {without > 0 && !today.holiday && (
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
  rows: Post[];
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
                  onClick={(event) => plainClick(event, () => openPost(row.id))}
                >
                  {row.title}
                </a>
                <span>
                  {POST_KINDS[row.kind as keyof typeof POST_KINDS]} ·{" "}
                  {dateLabel(postedAt(row))} · {row.audience}
                </span>
              </div>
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
