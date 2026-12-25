"use client";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { z } from "zod";
import { ArrowLeft, ChevronRight, Clock, Plus } from "lucide-react";
import { api, capital, okSchema, type Session } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import {
  clockLabel,
  collegeDate,
  collegeToday,
  dateTimeInput,
  typedMoment,
  ZONE,
} from "../lib/documents";
import {
  attendanceSchema,
  googleStatusSchema,
  meetingsSchema,
  type GoogleStatus,
  type Meeting,
} from "../lib/meetings";
import {
  openItem,
  plainClick,
  returnToPortalList,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import { moment, plural } from "../lib/reports";
import { useConnection } from "../lib/saved";
import { AudiencePicker } from "./audience-picker";
import { FirstItem, restTitle } from "./first-item";
import {
  FormDialog,
  LoadError,
  PageHeading,
  useNow,
  usePage,
} from "./interaction";
import { PageDrawing } from "./signed-out";

const MEETING_STATUS: Record<string, string> = {
  unavailable: "Link not ready",
  queued: "Being created",
  running: "Being created",
  uncertain: "Needs checking",
  failed: "Could not be created",
};
const JOB_KIND: Record<string, string> = {
  create: "Create the meeting",
  associate: "Check the link",
  discover: "Find calls",
  import: "Import attendance",
};
const JOB_STATUS: Record<string, string> = {
  queued: "Waiting",
  running: "Running",
  succeeded: "Done",
  failed: "Failed",
  uncertain: "Needs checking",
};
export const MEETING_TILE = "#e0eeff";
const MINUTE = 60_000;
type Mode = "link" | "create" | "associate";
type Conference = Meeting["conferences"][number];
/** Runs a request with the page busy, and shows what went wrong. */
type Act = (work: () => Promise<string | void>) => Promise<void>;

const errorText = (error: unknown) =>
  error instanceof Error ? error.message : "The request failed.";
const hrefOf = (meeting: Meeting) =>
  `${portalPaths.meetings}?meeting=${meeting.id}`;
const at = (meeting: Meeting) => Date.parse(meeting.starts);
/** A cancelled meeting stays in the list until its day is over. */
const listed = (meeting: Meeting) =>
  !meeting.cancelled || collegeDate(meeting.starts) >= collegeToday();
const isToday = (meeting: Meeting) =>
  collegeDate(meeting.starts) === collegeToday();
const part = (value: string, options: Intl.DateTimeFormatOptions) =>
  new Date(value).toLocaleDateString("en-IN", { ...options, timeZone: ZONE });
/** Whether this person looks after the meeting, and does not only attend it. */
const looksAfter = (meeting: Meeting) =>
  meeting.can_import ||
  meeting.can_read ||
  meeting.can_associate ||
  !!meeting.error ||
  meeting.jobs.length > 0;
/** Why nobody can join yet. Only the people who look after the meeting can do something about it. */
function LinkState({ meeting }: { meeting: Meeting }) {
  if (meeting.joinable) return null;
  return looksAfter(meeting) ? (
    <span className="meeting-trouble">
      {MEETING_STATUS[meeting.status] ?? capital(meeting.status)}
    </span>
  ) : (
    <span>The link comes later</span>
  );
}
const toImport = (meeting: Meeting) =>
  meeting.can_import &&
  meeting.conferences.some(({ ends, imported_at }) => ends && !imported_at);
const working = (meeting: Meeting) =>
  meeting.jobs.some(({ status }) => ["queued", "running"].includes(status));

/**
 * The one meeting to show large, the ones after it, and the earlier ones, newest first. Meetings
 * have no end time, so today's last started one stays first until another is about to begin or has
 * waited an hour, and otherwise until the end of its day.
 */
export function arrange(meetings: Meeting[], now: number) {
  const sorted = meetings.filter(listed).sort((a, b) => at(a) - at(b));
  const on = sorted.filter((meeting) => !meeting.cancelled);
  const ahead = on.filter((meeting) => at(meeting) > now);
  const begun = on.filter((meeting) => at(meeting) <= now);
  const last = begun.at(-1);
  const next = ahead.at(0);
  const replaced =
    last &&
    next &&
    isToday(next) &&
    (at(next) - now <= 15 * MINUTE || now - at(last) >= 60 * MINUTE);
  const first = last && isToday(last) && !replaced ? last : next;
  return {
    first,
    rest: sorted.filter(
      (meeting) =>
        meeting !== first && (meeting.cancelled || at(meeting) > now),
    ),
    earlier: begun.filter((meeting) => meeting !== first).reverse(),
  };
}

/** "40 minutes", "1 hour 20 minutes" or "5 hours": exact while it matters. */
export function span(ms: number) {
  const minutes = Math.round(ms / MINUTE);
  const hours = Math.floor(minutes / 60);
  return [
    hours && plural(hours, "hour"),
    hours < 3 && minutes % 60 && plural(minutes % 60, "minute"),
  ]
    .filter(Boolean)
    .join(" ");
}

/** How far away a meeting is: "Starts in 40 minutes", "Started 5 minutes ago", "In 2 days". */
function distance(meeting: Meeting, now: number) {
  const left = at(meeting) - now;
  if (Math.abs(left) < MINUTE) return "Starting now";
  if (left < 0)
    return isToday(meeting)
      ? `Started ${span(-left)} ago`
      : `Was on ${part(meeting.starts, { day: "numeric", month: "short" })}`;
  if (isToday(meeting)) return `Starts in ${span(left)}`;
  const days = Math.round(
    (Date.parse(collegeDate(meeting.starts)) - Date.parse(collegeToday())) /
      (1440 * MINUTE),
  );
  return days === 1 ? "Tomorrow" : `In ${days} days`;
}

/** "17:30" today, or "Fri, 25 Dec, 15:30". */
const when = (meeting: Meeting) =>
  isToday(meeting)
    ? clockLabel(meeting.starts)
    : `${part(meeting.starts, { weekday: "short" })}, ${moment(meeting.starts)}`;

function When({ meeting, day }: { meeting: Meeting; day?: boolean }) {
  return (
    <span className={`announcement-due${meeting.cancelled ? " is-off" : ""}`}>
      <Clock size={15} aria-hidden="true" />
      <time dateTime={meeting.starts}>
        {day && isToday(meeting) && "Today, "}
        {when(meeting)}
      </time>
    </span>
  );
}

function Fold({
  title,
  detail,
  open,
  rows,
  children,
}: {
  title: string;
  detail?: string;
  open?: boolean;
  rows?: boolean;
  children: ReactNode;
}) {
  return (
    <details className="fold" open={open}>
      <summary>
        <span>
          <strong>{title}</strong>
          {detail && <small>{detail}</small>}
        </span>
        <ChevronRight size={16} aria-hidden="true" />
      </summary>
      <div className={`fold-body${rows ? " is-rows" : ""}`}>{children}</div>
    </details>
  );
}

function MeetingRow({ meeting }: { meeting: Meeting }) {
  const year = part(meeting.starts, { year: "numeric" });
  return (
    <article className={`meeting-row${meeting.cancelled ? " is-off" : ""}`}>
      <div className="meeting-day" aria-hidden="true">
        <span>{part(meeting.starts, { month: "short" })}</span>
        <strong>{part(meeting.starts, { day: "numeric" })}</strong>
      </div>
      <div>
        <a
          className="post-title"
          href={hrefOf(meeting)}
          onClick={(event) =>
            plainClick(event, () => openItem(hrefOf(meeting)))
          }
        >
          {meeting.title}
        </a>
        <p>{meeting.audience}</p>
        {at(meeting) > Date.now() &&
          !meeting.joinable &&
          !meeting.cancelled && (
            <p>
              <LinkState meeting={meeting} />
            </p>
          )}
        {toImport(meeting) && <p>Attendance ready to import</p>}
      </div>
      <time className="meeting-time" dateTime={meeting.starts}>
        <span className="visually-hidden">
          {part(meeting.starts, { day: "numeric", month: "long" })}{" "}
        </span>
        {meeting.cancelled ? (
          <em>Cancelled</em>
        ) : (
          <strong>{clockLabel(meeting.starts)}</strong>
        )}
        {meeting.cancelled
          ? null
          : isToday(meeting)
            ? "Today"
            : year === part(new Date().toISOString(), { year: "numeric" }) ||
                at(meeting) > Date.now()
              ? part(meeting.starts, { weekday: "short" })
              : year}
      </time>
    </article>
  );
}

/** The next meeting large, the others by date, and the earlier ones and the Google account folded. */
function MeetingList({
  meetings,
  connection,
  returned,
  busy,
  act,
  join,
  reload,
}: {
  meetings: Meeting[];
  connection: GoogleStatus;
  /** What Google answered, when the person just came back from there. */
  returned: string | null;
  busy: boolean;
  act: Act;
  join: (meeting: Meeting) => void;
  reload: () => Promise<void>;
}) {
  const now = useNow();
  const { first, rest, earlier } = arrange(meetings, now);
  const coming = usePage(rest, "coming");
  const past = usePage(earlier, "earlier");
  const today = first && isToday(first);
  const joins = first?.joinable && today;
  const waiting = earlier.filter(toImport).length;
  const staff = connection.can_organize || connection.organizer_connected;
  const account = connection.configured || staff;
  return (
    <div className="first-list">
      {first ? (
        <FirstItem
          art={<PageDrawing view="meetings" />}
          tile={MEETING_TILE}
          label={
            today
              ? distance(first, now).replace(/^Starts/, "Today, starts")
              : `Next meeting, ${distance(first, now).replace(/^[TI]/, (letter) => letter.toLowerCase())}`
          }
          title={first.title}
          facts={
            <>
              <span>{first.audience}</span>
              <When meeting={first} />
              <LinkState meeting={first} />
              {joins && looksAfter(first) && (
                <a
                  className="text-button"
                  href={hrefOf(first)}
                  onClick={(event) =>
                    plainClick(event, () => openItem(hrefOf(first)))
                  }
                >
                  Attendance and link
                </a>
              )}
            </>
          }
          action={joins ? "Join on Google Meet" : "See the meeting"}
          href={hrefOf(first)}
          open={() => (joins ? join(first) : openItem(hrefOf(first)))}
        />
      ) : (
        <section className="first-none">
          <PageDrawing view="meetings" />
          <div>
            <h2>No meetings coming up</h2>
            <p>New meetings from your college appear here.</p>
          </div>
        </section>
      )}
      {rest.length > 0 && (
        <section>
          <h2>
            {first || rest.some(({ cancelled }) => !cancelled)
              ? restTitle(rest.length)
              : "Cancelled"}
          </h2>
          {coming.rows.map((meeting) => (
            <MeetingRow key={meeting.id} meeting={meeting} />
          ))}
          {coming.more}
        </section>
      )}
      {(earlier.length > 0 || account) && (
        <div className="folds">
          {earlier.length > 0 && (
            <Fold
              title={plural(earlier.length, "earlier meeting")}
              detail={
                waiting
                  ? `${plural(waiting, "meeting has", "meetings have")} attendance to import`
                  : undefined
              }
              rows
            >
              {past.rows.map((meeting) => (
                <MeetingRow key={meeting.id} meeting={meeting} />
              ))}
              {past.more}
            </Fold>
          )}
          {account && (
            <GoogleAccount
              connection={connection}
              staff={staff}
              open={!!returned}
              busy={busy}
              act={act}
              reload={reload}
            />
          )}
        </div>
      )}
    </div>
  );
}

function GoogleAccount({
  connection,
  staff,
  open,
  busy,
  act,
  reload,
}: {
  connection: GoogleStatus;
  staff: boolean;
  open: boolean;
  busy: boolean;
  act: Act;
  reload: () => Promise<void>;
}) {
  const { configured, identity_connected, organizer_connected } = connection;
  const connect = (purpose: "identity" | "organizer") =>
    act(async () => {
      const result = await api("google/connect", z.object({ url: z.url() }), {
        purpose,
      });
      window.location.assign(result.url);
    });
  return (
    <Fold
      title={
        staff || identity_connected
          ? "Google account"
          : "Get your attendance counted"
      }
      detail={
        !configured
          ? "Google is not set up on this portal"
          : organizer_connected
            ? "Connected as organizer"
            : identity_connected
              ? "Connected"
              : staff
                ? "Not connected"
                : "Connect your college Google account once"
      }
      open={open}
    >
      <p>
        {!configured
          ? "You can still share existing Meet links, but not create meetings or import attendance."
          : identity_connected
            ? "Your attendance can be matched to your college Google account."
            : "Connect your college Google account so that your attendance can be matched to you. Google asks for your permission first."}
      </p>
      {configured && connection.can_organize && (
        <p>
          Connecting as organizer also lets the portal create meetings and
          import attendance through your Google account.
        </p>
      )}
      {configured && (
        <div className="meeting-actions">
          {!identity_connected && (
            <button
              type="button"
              className={`button${staff ? "" : " primary"}`}
              disabled={busy}
              onClick={() => void connect("identity")}
            >
              Connect my Google account
            </button>
          )}
          {connection.can_organize && (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => void connect("organizer")}
            >
              {organizer_connected
                ? "Reconnect as organizer"
                : "Connect as organizer"}
            </button>
          )}
          {organizer_connected && (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  await api("google/disconnect", okSchema, {});
                  await reload();
                  return "The portal can no longer use your account as organizer. Your own connection and imported attendance are kept.";
                })
              }
            >
              Stop being organizer
            </button>
          )}
        </div>
      )}
      <p className="muted small">
        This is used only to match your attendance. It does not sign you in or
        change what you may do here.
      </p>
    </Fold>
  );
}

function Attendance({ conference }: { conference: Conference }) {
  const { id, imported_at } = conference;
  const [report, setReport] = useState<z.infer<typeof attendanceSchema> | null>(
    null,
  );
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      setReport(await api(`conferences/${id}/attendance`, attendanceSchema));
    } catch (e) {
      setError(errorText(e));
    }
  }, [id]);
  // A new import changes the report.
  useEffect(() => void load(), [load, imported_at]);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!report)
    return (
      <p role="status" className="muted">
        Loading the attendance…
      </p>
    );
  return (
    <div className="meeting-report">
      <p className="notice">{report.explanation}</p>
      {!report.imported_at ? (
        <p>No completed import is available.</p>
      ) : (
        <>
          <p>
            Last imported {moment(report.imported_at)}. Totals merge overlapping
            devices and rejoins.
          </p>
          <div
            className="table-wrap"
            role="region"
            aria-label="Conference attendance"
            tabIndex={0}
          >
            <table className="stacked-table">
              <thead>
                <tr>
                  <th>Participant</th>
                  <th>Identity</th>
                  <th>Connected for</th>
                  <th>Sessions</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((r, i) => (
                  <tr key={r.user_id ?? `guest-${i}`}>
                    <td>{r.display_name}</td>
                    <td data-label="Identity">
                      {r.user_id
                        ? `${r.portal_name} · verified${r.in_audience ? " · audience" : " · outside audience"}`
                        : "Unmatched participant"}
                    </td>
                    <td data-label="Connected for">
                      {Math.floor(r.seconds / 60)}m {r.seconds % 60}s
                    </td>
                    <td data-label="Sessions">{r.sessions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Audience without a matched session</h3>
          <p className="fine-print">
            These accounts may have joined using an unlinked or anonymous
            identity.
          </p>
          {report.without_matched_session.map((u) => (
            <p key={u.user_id}>{u.name}</p>
          ))}
          {!report.without_matched_session.length && (
            <p>Every audience account has a matched session.</p>
          )}
        </>
      )}
    </div>
  );
}

/** What staff do with one meeting: its calls and their attendance, and its link. */
function StaffTools({
  meeting,
  connection,
  busy,
  act,
  reload,
}: {
  meeting: Meeting;
  connection: GoogleStatus;
  busy: boolean;
  act: Act;
  reload: () => Promise<void>;
}) {
  const [shown, setShown] = useState<number | null>(null);
  const pending = working(meeting);
  const ask = (
    kind: "discover" | "import" | "associate",
    more: { conference_id?: number; join_uri?: string } = {},
  ) =>
    act(async () => {
      await api(`meetings/${meeting.id}/jobs`, z.object({ id: z.string() }), {
        operation: crypto.randomUUID(),
        kind,
        ...more,
      });
      await reload();
    });
  const calls = [...meeting.conferences].sort(
    (a, b) => Date.parse(b.starts ?? "") - Date.parse(a.starts ?? ""),
  );
  return (
    <>
      <section>
        <div className="meeting-heading">
          <h2>Attendance</h2>
          {meeting.can_import && (
            <button
              type="button"
              className="button"
              disabled={busy || pending}
              onClick={() => void ask("discover")}
            >
              Find calls
            </button>
          )}
        </div>
        {pending && (
          <p role="status" className="muted small">
            Waiting for Google. This page updates by itself.
          </p>
        )}
        {meeting.error && <p className="notice">{meeting.error}</p>}
        {!calls.length && !pending && (
          <p className="muted small">
            {meeting.can_import
              ? "No calls yet. After the call ends, press Find calls."
              : !connection.configured
                ? "Google is not set up on this portal, so attendance cannot be imported."
                : meeting.can_associate
                  ? "Check the Google Meet link below first. Then attendance can be imported."
                  : "No attendance has been imported yet."}
          </p>
        )}
        {calls.map((call) => (
          <div key={call.id} className="meeting-call">
            <p>
              <strong>
                {call.starts ? `Call on ${moment(call.starts)}` : call.resource}
              </strong>
              <small>
                {!call.ends
                  ? "Still going on"
                  : call.imported_at
                    ? "Attendance imported"
                    : "Ended, attendance not imported yet"}
              </small>
            </p>
            <div>
              {meeting.can_import && call.ends && (
                <button
                  type="button"
                  className="button"
                  disabled={busy || pending}
                  onClick={() => void ask("import", { conference_id: call.id })}
                >
                  {call.imported_at ? "Import again" : "Import"}
                </button>
              )}
              {meeting.can_read && call.imported_at && (
                <button
                  type="button"
                  className="button"
                  aria-expanded={shown === call.id}
                  onClick={() => setShown(shown === call.id ? null : call.id)}
                >
                  {shown === call.id ? "Hide attendance" : "See attendance"}
                </button>
              )}
            </div>
            {shown === call.id && <Attendance conference={call} />}
          </div>
        ))}
      </section>
      {(meeting.can_associate || meeting.jobs.length > 0) && (
        <div className="folds">
          {meeting.can_associate && (
            <Fold
              title="Check the Google Meet link"
              detail="Needed before attendance can be imported"
            >
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const link = new FormData(event.currentTarget).get("link");
                  if (typeof link === "string")
                    void ask("associate", { join_uri: link });
                }}
              >
                <label className="field">
                  Google Meet link
                  <input
                    name="link"
                    type="url"
                    placeholder="https://meet.google.com/abc-defg-hij"
                    required
                  />
                </label>
                <p className="muted small">
                  The organizer&apos;s Google account must have access to it.
                </p>
                <button className="button" disabled={busy || pending}>
                  Check and use this link
                </button>
              </form>
            </Fold>
          )}
          {meeting.jobs.length > 0 && (
            <Fold title="Requests to Google">
              {meeting.jobs.map((job) => (
                <p key={job.id} className="small">
                  {JOB_KIND[job.kind] ?? capital(job.kind)}:{" "}
                  {(
                    JOB_STATUS[job.status] ?? capital(job.status)
                  ).toLowerCase()}
                  , {plural(job.attempts, "attempt")}
                  {job.error && `. ${job.error}`}
                </p>
              ))}
            </Fold>
          )}
        </div>
      )}
    </>
  );
}

/** Correct a meeting. A new time sends a message, and the window says so. */
function ChangeMeeting({
  meeting,
  change: { invited, join_uri },
  reload,
  close,
}: {
  meeting: Meeting;
  change: NonNullable<Meeting["change"]>;
  reload: () => Promise<void>;
  close: () => void;
}) {
  const before = dateTimeInput(meeting.starts);
  const [title, setTitle] = useState(meeting.title);
  const [starts, setStarts] = useState(before);
  const [uri, setUri] = useState(join_uri ?? "");
  return (
    <FormDialog
      title="Change meeting"
      confirm="Save changes"
      close={close}
      save={async () => {
        await api(`meetings/${meeting.id}/change`, okSchema, {
          title: title.trim(),
          starts: typedMoment(starts, meeting.starts),
          ...(join_uri !== null && { join_uri: uri.trim() }),
        });
        await reload();
      }}
    >
      <label className="field">
        Title
        <input
          required
          maxLength={200}
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <label className="field">
        Starts
        <input
          type="datetime-local"
          required
          value={starts}
          onChange={(event) => setStarts(event.target.value)}
        />
      </label>
      {join_uri !== null && (
        <label className="field">
          Google Meet link
          <input
            type="url"
            required
            value={uri}
            onChange={(event) => setUri(event.target.value)}
          />
        </label>
      )}
      {starts !== before && invited > 0 && (
        <p className="muted" role="status">
          The time is new, so {plural(invited, "student gets", "students get")}{" "}
          a message.
        </p>
      )}
    </FormDialog>
  );
}

function CancelMeeting({
  meeting,
  invited,
  reload,
  close,
}: {
  meeting: Meeting;
  invited: number;
  reload: () => Promise<void>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <FormDialog
      title="Cancel this meeting?"
      confirm="Cancel meeting"
      back="Keep meeting"
      danger
      ready={!!reason.trim()}
      close={close}
      save={async () => {
        await api(`meetings/${meeting.id}/cancel`, okSchema, {
          reason: reason.trim(),
        });
        await reload();
      }}
    >
      <p className="muted">
        {invited > 0 &&
          `${plural(invited, "student gets", "students get")} a message with your reason. `}
        This cannot be undone.
      </p>
      <label className="field">
        Reason for students
        <textarea
          data-initial-focus
          required
          maxLength={500}
          rows={3}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
    </FormDialog>
  );
}

/** One meeting, built like the page of a post: a phone keeps the button to join at the bottom. */
function MeetingPage({
  meeting,
  connection,
  busy,
  act,
  join,
  reload,
  notice,
}: {
  meeting: Meeting;
  connection: GoogleStatus;
  busy: boolean;
  act: Act;
  join: (meeting: Meeting) => void;
  reload: () => Promise<void>;
  notice: ReactNode;
}) {
  const heading = useId();
  const now = useNow();
  const { offline } = useConnection();
  const today = isToday(meeting);
  const over = !today && at(meeting) < now;
  const [shown, setShown] = useState<"change" | "cancel" | null>(null);
  const { change } = meeting;
  const changeButton = (place: string) =>
    change && (
      <button
        type="button"
        className={`button ${place}`}
        disabled={busy || offline}
        onClick={() => setShown("change")}
      >
        Change meeting
      </button>
    );
  return (
    <div className="post-frame">
      <div className="post-page">
        <header
          className="post-top"
          style={{ "--band": MEETING_TILE } as CSSProperties}
        >
          <button
            type="button"
            className="text-button"
            onClick={() => returnToPortalList(portalPaths.meetings)}
          >
            <ArrowLeft size={17} aria-hidden="true" />
            Meetings
          </button>
          <div className="post-heading">
            <div>
              <h1>{meeting.title}</h1>
              <p className="post-byline">For {meeting.audience}</p>
              <When meeting={meeting} day />
            </div>
            <span className="post-art">
              <PageDrawing view="meetings" />
            </span>
          </div>
        </header>
        <div className="post-text meeting-text">
          {notice}
          {meeting.cancelled ? (
            <section className="called-off">
              <h2>This meeting is cancelled</h2>
              <p>{meeting.cancel_reason}</p>
            </section>
          ) : (
            <p>
              {over
                ? "The call took place on Google Meet."
                : "The call takes place on Google Meet."}
              {!over &&
                !looksAfter(meeting) &&
                (connection.identity_connected
                  ? " Join with your college Google account, so that your attendance can be matched to you."
                  : connection.configured &&
                    " To have your attendance counted, connect your college Google account on the Meetings page once, and join with it.")}
            </p>
          )}
          {looksAfter(meeting) &&
            (!meeting.cancelled || meeting.conferences.length > 0) && (
              <StaffTools
                meeting={meeting}
                connection={connection}
                busy={busy}
                act={act}
                reload={reload}
              />
            )}
        </div>
        <aside aria-label={meeting.cancelled ? "Details" : "Join this meeting"}>
          {!meeting.cancelled && (
            <section
              className={`answer answer-bar${today && meeting.joinable ? "" : " is-quiet"}`}
              aria-labelledby={heading}
            >
              <div className="answer-heading">
                <h2 id={heading}>{distance(meeting, now)}</h2>
                {!meeting.joinable && (
                  <p className="muted small">
                    <LinkState meeting={meeting} />
                  </p>
                )}
              </div>
              {meeting.joinable && (
                <button
                  type="button"
                  className={`button${today ? " primary" : ""}`}
                  disabled={busy || offline}
                  onClick={() => join(meeting)}
                >
                  {offline
                    ? "Reconnect to join"
                    : over
                      ? "Open Google Meet"
                      : "Join on Google Meet"}
                </button>
              )}
              {changeButton("answer-wide")}
            </section>
          )}
          {changeButton("answer-narrow")}
          <dl className="post-facts">
            <div>
              <dt>For</dt>
              <dd>{meeting.audience}</dd>
            </div>
          </dl>
          {change && (
            <button
              type="button"
              className="text-button post-remove"
              disabled={busy || offline}
              onClick={() => setShown("cancel")}
            >
              Cancel meeting
            </button>
          )}
        </aside>
      </div>
      {change && shown === "change" && (
        <ChangeMeeting
          meeting={meeting}
          change={change}
          reload={reload}
          close={() => setShown(null)}
        />
      )}
      {change && shown === "cancel" && (
        <CancelMeeting
          meeting={meeting}
          invited={change.invited}
          reload={reload}
          close={() => setShown(null)}
        />
      )}
    </div>
  );
}

function MeetingCreator({
  session,
  connection,
  busy,
  act,
  created,
}: {
  session: Session;
  connection: GoogleStatus;
  busy: boolean;
  act: Act;
  created: () => Promise<void>;
}) {
  const [title, setTitle] = useState("");
  const [uri, setUri] = useState("");
  const [starts, setStarts] = useState("");
  const [mode, setMode] = useState<Mode>("link");
  const [audience, setAudience] = useState<string[]>([]);
  const [operation, setOperation] = useState("");
  return (
    <form
      className="panel editor meeting-creator"
      onSubmit={(event) => {
        event.preventDefault();
        void act(async () => {
          // The same id for a second try, so that a lost answer never makes two meetings.
          const id = operation || crypto.randomUUID();
          setOperation(id);
          await api("meetings", z.object({ id: z.number() }), {
            operation: id,
            title,
            starts: new Date(starts).toISOString(),
            audience,
            mode,
            join_uri: mode === "create" ? "" : uri,
          });
          await created();
          return mode === "link"
            ? "Meeting shared."
            : "Meeting saved. Google is preparing it, and this page updates by itself.";
        });
      }}
    >
      <label className="field">
        Title
        <input
          required
          maxLength={200}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
            setOperation("");
          }}
        />
      </label>
      <label className="field">
        Meeting source
        <select
          value={mode}
          onChange={(e) => {
            const value = e.target.value;
            if (value === "link" || value === "create" || value === "associate")
              setMode(value);
            setOperation("");
          }}
        >
          <option value="link">Share an existing link</option>
          <option
            value="create"
            disabled={!connection.configured || !connection.organizer_connected}
          >
            Create a new Google space
          </option>
          {session.areas.some((a) =>
            a.permissions.includes("meeting.manage"),
          ) && (
            <option
              value="associate"
              disabled={
                !connection.configured || !connection.organizer_connected
              }
            >
              Associate and verify an existing space
            </option>
          )}
        </select>
      </label>
      {mode !== "link" && (
        <p className="notice">
          Google sets this up in the background. It does not start a call or
          send a calendar invitation. Do not submit again while it is being
          created.
        </p>
      )}
      {mode !== "create" && (
        <label className="field">
          Google Meet link
          <input
            type="url"
            required
            value={uri}
            onChange={(e) => {
              setUri(e.target.value);
              setOperation("");
            }}
            placeholder="https://meet.google.com/abc-defg-hij"
          />
        </label>
      )}
      <label className="field">
        Starts
        <input
          type="datetime-local"
          required
          value={starts}
          onChange={(e) => {
            setStarts(e.target.value);
            setOperation("");
          }}
          onInput={(e) => {
            setStarts(e.currentTarget.value);
            setOperation("");
          }}
        />
      </label>
      <AudiencePicker
        kind="meeting"
        value={audience}
        onChange={(keys) => {
          setAudience(keys);
          setOperation("");
        }}
      />
      <p className="fine-print">
        The meeting goes to the students in this audience when you share it.
        Later batch changes do not alter it. The portal keeps the join link
        private, but also let only the right people in on Google Meet.
      </p>
      <button className="button primary" disabled={busy}>
        Share meeting
      </button>
    </form>
  );
}

/** The Meetings page, or the one meeting that the address names. */
export function Meetings({
  session,
  chosen,
}: {
  session: Session;
  /** The meeting in the address. */
  chosen: number | null;
}) {
  const { params } = usePortalLocation();
  // What Google answered, kept after it leaves the address so that a reload does not repeat it.
  const [returned] = useState(() => params.get("google"));
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);
  const [connection, setConnection] = useState<GoogleStatus | null>(null);
  const [failed, setFailed] = useState("");
  const [message, setMessage] = useState(
    returned === "connected" ? "Your Google account is connected." : "",
  );
  const [busy, setBusy] = useState(false);
  const going = useRef(false);
  const mayShare = session.areas.some(({ permissions }) =>
    permissions.includes("meeting.create"),
  );
  const creating = mayShare && params.get("new") === "1";
  useEffect(() => {
    if (returned) updatePortalParams({ google: null }, true);
  }, [returned]);
  const reload = useCallback(async () => {
    const [items, status] = await Promise.all([
      api("meetings", meetingsSchema),
      api("google/status", googleStatusSchema),
    ]);
    setMeetings(items);
    setConnection(status);
    setFailed("");
    if (status.connection_error) setMessage(status.connection_error);
  }, []);
  const load = useCallback(() => {
    void reload().catch((e) => setFailed(errorText(e)));
  }, [reload]);
  useEffect(() => {
    load();
    // A link can become ready while the page stays open, so coming back reads the meetings again.
    const onReturn = () => {
      if (document.visibilityState === "visible") load();
    };
    document.addEventListener("visibilitychange", onReturn);
    return () => document.removeEventListener("visibilitychange", onReturn);
  }, [load]);
  // While Google works on a request, its result appears without a button to press.
  const pending = !!meetings?.some(working);
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, 10_000);
    return () => window.clearInterval(timer);
  }, [pending, load]);

  const act: Act = async (work) => {
    if (going.current) return;
    going.current = true;
    setBusy(true);
    setMessage("");
    try {
      setMessage((await work()) ?? "");
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      going.current = false;
      setBusy(false);
    }
  };
  const join = (meeting: Meeting) =>
    void act(async () => {
      const { url } = await api(
        `meetings/${meeting.id}/join`,
        z.object({ url: z.url() }),
        {},
      );
      window.location.assign(url);
    });

  const notice = message && (
    <p role="status" className="notice">
      {message}
    </p>
  );
  const meeting = meetings?.find(({ id }) => id === chosen);
  if (meeting && connection)
    return (
      <MeetingPage
        key={meeting.id}
        meeting={meeting}
        connection={connection}
        busy={busy}
        act={act}
        join={join}
        reload={reload}
        notice={notice}
      />
    );
  return (
    <>
      {chosen && meetings && (
        <p className="notice">This meeting is no longer available to you.</p>
      )}
      <PageHeading
        title="Meetings"
        actions={
          mayShare && (
            <button
              type="button"
              className="button"
              aria-expanded={creating}
              onClick={() =>
                updatePortalParams({ new: creating ? null : "1" }, true)
              }
            >
              <Plus size={17} aria-hidden="true" />
              Share a meeting
            </button>
          )
        }
      />
      {notice}
      {failed && !meetings && <LoadError message={failed} retry={load} />}
      {!failed && !meetings && (
        <p role="status" className="muted">
          Loading your meetings…
        </p>
      )}
      {connection && creating && (
        <MeetingCreator
          session={session}
          connection={connection}
          busy={busy}
          act={act}
          created={async () => {
            await reload();
            updatePortalParams({ new: null }, true);
          }}
        />
      )}
      {meetings && connection && (
        <MeetingList
          meetings={meetings}
          connection={connection}
          returned={returned}
          busy={busy}
          act={act}
          join={join}
          reload={reload}
        />
      )}
    </>
  );
}
