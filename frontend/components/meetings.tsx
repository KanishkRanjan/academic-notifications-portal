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
import { ArrowLeft, ChevronRight, Clock, Copy, Plus } from "lucide-react";
import { api, capital, okSchema, type Session } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import {
  changedFields,
  clockLabel,
  collegeDate,
  collegeToday,
  collegeMoment,
  dateTimeInput,
  ZONE,
} from "../lib/documents";
import {
  attendanceSchema,
  googleStatusSchema,
  meetingsSchema,
  shortAudience,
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
import { reread, useMissed, wasRead } from "../lib/reread";
import { visited } from "../lib/visited";
import { CreateMeeting, EntryField } from "./create-meeting";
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
  queued: "Link is being made",
  failed: "No link yet",
};
const JOB_KIND: Record<string, string> = {
  create: "Make the link",
  entry: "Set who can join",
  guests: "Add the students",
  discover: "Find calls",
  import: "Import attendance",
};
const JOB_STATUS: Record<string, string> = {
  queued: "Waiting",
  running: "Running",
  succeeded: "Done",
  failed: "Failed",
};
export const MEETING_TILE = "#e0eeff";
const MINUTE = 60_000;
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
/** One that starts late in the evening goes on after midnight. Django counts it the same way. */
const LONGEST = 3 * 60 * MINUTE;
const isOver = (meeting: Meeting, now: number) =>
  at(meeting) < now - LONGEST && !isToday(meeting);
/** Whether it is a meeting to join: today's, or one that began before midnight. */
const isCurrent = (meeting: Meeting, now: number) =>
  isToday(meeting) || (at(meeting) <= now && !isOver(meeting, now));
const part = (value: string, options: Intl.DateTimeFormatOptions) =>
  new Date(value).toLocaleDateString("en-IN", { ...options, timeZone: ZONE });
/** Whether this person looks after the meeting, and does not only attend it. */
const looksAfter = (meeting: Meeting) =>
  meeting.can_import ||
  meeting.can_read ||
  !!meeting.link ||
  !!meeting.change ||
  !!meeting.error ||
  meeting.jobs.length > 0;
/** Whether there is no link yet. Staff who only read attendance cannot join one that is there. */
const lacksLink = (meeting: Meeting) => meeting.status in MEETING_STATUS;
/** Why nobody can join yet. Only the people who look after the meeting can do something about it. */
function LinkState({ meeting }: { meeting: Meeting }) {
  if (!lacksLink(meeting)) return null;
  return looksAfter(meeting) ? (
    <span className="meeting-trouble">{MEETING_STATUS[meeting.status]}</span>
  ) : (
    <span>The link comes later</span>
  );
}
const toImport = (meeting: Meeting) =>
  meeting.can_import &&
  meeting.conferences.some(({ ends, imported_at }) => ends && !imported_at);
const working = (meeting: Meeting) =>
  meeting.jobs.some(({ status }) => ["queued", "running"].includes(status));

/** A meeting in the list. A divided one is a single entry, shown as the call that matters now. */
export type Listed = Meeting & { calls: Meeting[] };

/** When a call is over: after its length, or an hour for a meeting without one. */
const endOf = (meeting: Meeting) =>
  at(meeting) + (meeting.minutes ?? 60) * MINUTE;
/** Whether it took place already, as Django counts it: one without a length has no end to tell by. */
const hasEnded = (meeting: Meeting, now: number) =>
  isOver(meeting, now) || (!!meeting.minutes && endOf(meeting) <= now);
const goingOn = (meeting: Meeting, now: number) =>
  !meeting.cancelled && at(meeting) <= now && now < endOf(meeting);

/** The calls of one divided meeting together, by time. */
export function together(meetings: Meeting[], now: number): Listed[] {
  const groups = new Map<string, Meeting[]>();
  for (const meeting of meetings) {
    const key = meeting.group ?? String(meeting.id);
    groups.set(key, [...(groups.get(key) ?? []), meeting]);
  }
  return [...groups.values()].map((found) => {
    const calls = found.sort((a, b) => at(a) - at(b) || a.id - b.id);
    const on = calls.filter(({ cancelled }) => !cancelled);
    const shown = on.find((call) => endOf(call) > now) ?? on.at(-1) ?? calls[0];
    return { ...shown, calls };
  });
}

/**
 * The one meeting to show large, the ones after it, and the earlier ones, newest first. Meetings
 * have no end time, so today's last started one stays first until another is about to begin or has
 * waited an hour, and otherwise until the end of its day.
 */
export function arrange(meetings: Listed[], now: number) {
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
  const first = last && isCurrent(last, now) && !replaced ? last : next;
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
    return isCurrent(meeting, now)
      ? `Started ${span(-left)} ago`
      : `Was on ${part(meeting.starts, { day: "numeric", month: "short" })}`;
  if (isToday(meeting)) return `Starts in ${span(left)}`;
  const days = Math.round(
    (Date.parse(collegeDate(meeting.starts)) - Date.parse(collegeToday())) /
      (1440 * MINUTE),
  );
  return days === 1 ? "Tomorrow" : `In ${days} days`;
}

/** "17:30", or "17:30 to 17:45" for a call with a length. */
const clock = (meeting: Meeting) =>
  clockLabel(meeting.starts) +
  (meeting.minutes
    ? ` to ${clockLabel(new Date(endOf(meeting)).toISOString())}`
    : "");

/** "Fri, 25 Dec". */
const day = (meeting: Meeting) =>
  `${part(meeting.starts, { weekday: "short" })}, ${part(meeting.starts, { day: "numeric", month: "short" })}`;
/** "17:30" today, or "Fri, 25 Dec, 15:30". */
const when = (meeting: Meeting) =>
  isToday(meeting) ? clock(meeting) : `${day(meeting)}, ${clock(meeting)}`;

/** Who it is for, or how many calls there are. */
const forWhom = ({ calls, audience }: Listed) =>
  calls.length > 1 ? plural(calls.length, "call") : shortAudience(audience);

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

function MeetingRow({ meeting }: { meeting: Listed }) {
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
        <p>{forWhom(meeting)}</p>
        {at(meeting) > Date.now() &&
          lacksLink(meeting) &&
          !meeting.cancelled && (
            <p>
              <LinkState meeting={meeting} />
            </p>
          )}
        {meeting.calls.some(toImport) && <p>Attendance ready to import</p>}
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
  student,
  connection,
  returned,
  busy,
  act,
  join,
  reload,
}: {
  meetings: Meeting[];
  /** Attendance is counted for students only, so nobody else is asked to connect an account for it. */
  student: boolean;
  connection: GoogleStatus;
  /** What Google answered, when the person just came back from there. */
  returned: string | null;
  busy: boolean;
  act: Act;
  join: (meeting: Meeting) => void;
  reload: () => Promise<void>;
}) {
  const now = useNow();
  const own = student && connection.configured;
  const { first, rest, earlier } = arrange(together(meetings, now), now);
  const coming = usePage(rest, "coming");
  const past = usePage(earlier, "earlier");
  const today = first && isCurrent(first, now);
  const joins = first?.joinable && today;
  const waiting = earlier.filter(({ calls }) => calls.some(toImport)).length;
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
              <span>{forWhom(first)}</span>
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
                  {first.calls.length > 1
                    ? "See all calls"
                    : "Details and link"}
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
      {(earlier.length > 0 || own || connection.accounts) && (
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
          {own && (
            <OwnAccount
              connection={connection}
              open={!!returned}
              busy={busy}
              act={act}
            />
          )}
          {connection.accounts && (
            <MeetingAccount
              accounts={connection.accounts}
              configured={connection.configured}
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

const connect = (act: Act, purpose: "identity" | "host") =>
  void act(async () => {
    const result = await api("google/connect", z.object({ url: z.url() }), {
      purpose,
    });
    window.location.assign(result.url);
  });

/** A person's own Google account, by which the attendance finds them. */
function OwnAccount({
  connection: { identity_connected },
  open,
  busy,
  act,
}: {
  connection: GoogleStatus;
  open: boolean;
  busy: boolean;
  act: Act;
}) {
  return (
    <Fold
      title={
        identity_connected
          ? "Your Google account"
          : "Get your attendance counted"
      }
      detail={
        identity_connected
          ? "Connected"
          : "Connect your college Google account once"
      }
      open={open}
    >
      <p>
        {identity_connected
          ? "Your attendance can be matched to your college Google account."
          : "Connect your college Google account so that your attendance can be matched to you. Google asks for your permission first."}
      </p>
      {!identity_connected && (
        <div className="meeting-actions">
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => connect(act, "identity")}
          >
            Connect my Google account
          </button>
        </div>
      )}
      <p className="muted small">
        This is used only to match your attendance. It does not sign you in or
        change what you may do here.
      </p>
    </Fold>
  );
}

/** The one Google account that makes the links of all meetings, for whoever may connect it. */
function MeetingAccount({
  accounts,
  configured,
  open,
  busy,
  act,
  reload,
}: {
  accounts: NonNullable<GoogleStatus["accounts"]>;
  configured: boolean;
  open: boolean;
  busy: boolean;
  act: Act;
  reload: () => Promise<void>;
}) {
  const current = accounts.find((account) => account.current);
  const [removing, setRemoving] = useState<(typeof accounts)[number] | null>(
    null,
  );
  return (
    <Fold
      title="Google account for meetings"
      detail={
        !configured
          ? "Google is not set up on this portal"
          : !current
            ? "Not connected, so staff paste their own links"
            : current.working
              ? current.email
              : "Google ended the connection"
      }
      open={open || (!!current && !current.working)}
    >
      <p>
        {configured
          ? "Campus makes the Google Meet links of all meetings with this account. Staff do not need to connect anything."
          : "Whoever runs the server has to enter the Google settings first. Until then, staff paste their own Meet links."}
      </p>
      {current && (
        <form
          key={current.id}
          className="account-limit"
          onSubmit={(event) => {
            event.preventDefault();
            const capacity = Number(
              new FormData(event.currentTarget).get("capacity"),
            );
            void act(async () => {
              await api("google/capacity", okSchema, {
                account: current.id,
                capacity,
              });
              await reread(reload);
              return `One call now takes ${capacity} people.`;
            });
          }}
        >
          <label className="field">
            People in one call
            <input
              name="capacity"
              type="number"
              min={2}
              max={1000}
              required
              defaultValue={current.capacity}
            />
          </label>
          <button className="button" disabled={busy}>
            Save
          </button>
          <p className="muted small">
            This depends on the Google plan: 100 for a personal account, more
            for most paid ones. Larger meetings are divided into several calls.
          </p>
        </form>
      )}
      {configured && (
        <div className="meeting-actions">
          <button
            type="button"
            className={`button${current?.working ? "" : " primary"}`}
            disabled={busy}
            onClick={() => connect(act, "host")}
          >
            {!current
              ? "Connect a Google account"
              : current.working
                ? "Use another account"
                : "Connect again"}
          </button>
          {current && (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => setRemoving(current)}
            >
              Remove
            </button>
          )}
        </div>
      )}
      {accounts
        .filter((account) => !account.current)
        .map((account) => (
          <p key={account.id} className="small">
            {account.email} made earlier meetings and is still used for their
            attendance.{" "}
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => setRemoving(account)}
            >
              Remove
            </button>
          </p>
        ))}
      {removing && (
        <FormDialog
          title="Remove this Google account?"
          confirm="Remove account"
          danger
          close={() => setRemoving(null)}
          save={async () => {
            await api("google/disconnect", okSchema, { account: removing.id });
            await reread(reload);
          }}
        >
          <p className="muted">
            {removing.current && "Campus can no longer make Meet links. "}
            Links that {removing.email} made still work, but their attendance
            can no longer be imported.
          </p>
        </FormDialog>
      )}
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
                        ? `${[r.portal_name, r.registration].filter(Boolean).join(", ")} · verified${r.in_audience ? " · audience" : " · outside audience"}`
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
            <p key={u.user_id}>
              {[u.name, u.registration].filter(Boolean).join(", ")}
            </p>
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
  busy,
  act,
  reload,
}: {
  meeting: Meeting;
  busy: boolean;
  act: Act;
  reload: () => Promise<void>;
}) {
  const [shown, setShown] = useState<number | null>(null);
  const pending = working(meeting);
  const ask = (
    kind: "create" | "entry" | "guests" | "discover" | "import",
    more: { conference_id?: number } = {},
  ) =>
    act(async () => {
      await api(`meetings/${meeting.id}/jobs`, z.object({ id: z.string() }), {
        operation: crypto.randomUUID(),
        kind,
        ...more,
      });
      await reread(reload);
    });
  const calls = [...meeting.conferences].sort(
    (a, b) => Date.parse(b.starts ?? "") - Date.parse(a.starts ?? ""),
  );
  const { guests, change, entry } = meeting;
  const inviting = meeting.jobs.some(
    ({ kind, status }) =>
      kind === "guests" && ["queued", "running"].includes(status),
  );
  const stopped = meeting.jobs.find(
    ({ kind, status }) => kind === "guests" && status === "failed",
  );
  const asks = entry && (entry.state !== "set" || guests);
  // With several calls on the page, say which one this is about.
  const ofCall = meeting.group && ` of the ${clockLabel(meeting.starts)} call`;
  const again = (kind: "create" | "entry" | "guests") =>
    change &&
    !pending && (
      <button
        type="button"
        className="button"
        disabled={busy}
        onClick={() => void ask(kind)}
      >
        Try again
      </button>
    );
  return (
    <>
      {!meeting.cancelled && (meeting.link || lacksLink(meeting) || asks) && (
        <section>
          <h2>
            {meeting.link || lacksLink(meeting) ? "Link" : "Who can join"}
            {ofCall}
          </h2>
          {meeting.link && <CopyLink link={meeting.link} />}
          {lacksLink(meeting) && (
            <div className="meeting-call">
              <p>
                {meeting.status === "failed"
                  ? "Google could not make the link."
                  : "Google is making the link. This page updates by itself."}
                {meeting.error && <small>{meeting.error}</small>}
              </p>
              {meeting.status === "failed" && again("create")}
            </div>
          )}
          {entry && entry.state !== "set" && (
            <div className="meeting-call">
              <p>
                {entry.state === "waiting" ? (
                  <>Google is changing who can join.</>
                ) : (
                  <strong className="meeting-trouble">
                    Google did not change who can join.
                  </strong>
                )}
                <small>
                  {entry.wanted === "invited"
                    ? "Until then, everyone with the link gets in."
                    : "Until then, only invited students get in without asking."}
                </small>
              </p>
              {entry.state === "failed" && again("entry")}
            </div>
          )}
          {guests && entry?.state === "set" && (
            <div className="meeting-call">
              <p>
                {guests.waiting
                  ? `${guests.added} of ${plural(guests.added + guests.refused + guests.waiting, "student")} can join without asking. ${
                      inviting
                        ? "The others follow, about 80 each minute."
                        : "The others are not invited yet."
                    }`
                  : `${plural(guests.added, "student")} can join without asking.`}
                {guests.waiting > 0 && !inviting && stopped?.error && (
                  <small>{stopped.error}</small>
                )}
                {guests.refused > 0 && (
                  <small>
                    Google did not take{" "}
                    {plural(guests.refused, "address", "addresses")}. These
                    students have to ask in the call.
                  </small>
                )}
              </p>
              {(guests.refused > 0 || guests.waiting > 0) && again("guests")}
            </div>
          )}
        </section>
      )}
      {(meeting.can_import || meeting.can_read) && (
        <section>
          <div className="meeting-heading">
            <h2>Attendance{ofCall}</h2>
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
          {!calls.length && !pending && (
            <p className="muted small">
              {meeting.can_import
                ? "No calls yet. After the call ends, press Find calls."
                : meeting.link && meeting.change?.join_uri
                  ? "Attendance can be imported only for links that Campus made."
                  : "No attendance has been imported yet."}
            </p>
          )}
          {calls.map((call) => (
            <div key={call.id} className="meeting-call">
              <p>
                <strong>
                  {call.starts
                    ? `Call on ${moment(call.starts)}`
                    : call.resource}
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
                    onClick={() =>
                      void ask("import", { conference_id: call.id })
                    }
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
      )}
      {meeting.jobs.length > 0 && (
        <div className="folds">
          <Fold title="Requests to Google">
            {meeting.jobs.map((job) => (
              <p key={job.id} className="small">
                {JOB_KIND[job.kind] ?? capital(job.kind)}:{" "}
                {(JOB_STATUS[job.status] ?? capital(job.status)).toLowerCase()},{" "}
                {plural(job.attempts, "attempt")}
                {job.error && `. ${job.error}`}
              </p>
            ))}
          </Fold>
        </div>
      )}
    </>
  );
}

/** The link for staff to pass on. */
function CopyLink({ link }: { link: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="meeting-call">
      <p>{link.replace("https://", "")}</p>
      <button
        type="button"
        className="button"
        onClick={() =>
          void navigator.clipboard.writeText(link).then(() => setCopied(true))
        }
      >
        <Copy size={16} aria-hidden="true" />
        <span aria-live="polite">{copied ? "Copied" : "Copy link"}</span>
      </button>
    </div>
  );
}

/** The calls of a divided meeting. One person can go from one to the next. */
function CallList({
  calls,
  shown,
  busy,
  join,
}: {
  calls: Meeting[];
  shown: number;
  busy: boolean;
  join: (meeting: Meeting) => void;
}) {
  const now = useNow();
  const { offline } = useConnection();
  const days = new Set(calls.map(({ starts }) => collegeDate(starts))).size;
  return (
    <section>
      <h2>{plural(calls.length, "call")}</h2>
      <ol className="call-list">
        {calls.map((call) => (
          <li
            key={call.id}
            className={
              call.cancelled
                ? "is-off"
                : goingOn(call, now)
                  ? "is-now"
                  : undefined
            }
          >
            <span className="call-time">
              {days > 1 && <small>{day(call)}</small>}
              <time dateTime={call.starts}>{clock(call)}</time>
              {goingOn(call, now) && <em>Going on now</em>}
            </span>
            <span>
              <a
                href={hrefOf(call)}
                aria-current={call.id === shown || undefined}
                onClick={(event) =>
                  plainClick(event, () =>
                    updatePortalParams({ meeting: String(call.id) }, true),
                  )
                }
              >
                {shortAudience(call.audience)}
              </a>
              <small>{plural(call.invited ?? 0, "student")}</small>
            </span>
            {call.cancelled ? (
              <em>Cancelled</em>
            ) : call.joinable ? (
              <button
                type="button"
                className="button"
                aria-label={`Join the call of ${shortAudience(call.audience)}`}
                disabled={busy || offline}
                onClick={() => join(call)}
              >
                Join
              </button>
            ) : (
              <LinkState meeting={call} />
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** The calls that a change of all calls is about, and whether that is more than the one on the page. */
type Choice = { calls: Meeting[]; several: boolean; every: boolean };

/** Whether a change is for one call of a divided meeting or for all of them. */
function WhichCalls({
  choice: { calls, several, every },
  all,
  setAll,
}: {
  choice: Choice;
  all: boolean;
  setAll: (all: boolean) => void;
}) {
  if (!several) return null;
  const count = calls.length;
  return (
    <fieldset className="field entry-field">
      <legend>Which calls?</legend>
      {[false, true].map((value) => (
        <label key={String(value)} className="choice">
          <input
            type="radio"
            name="which"
            checked={all === value}
            onChange={() => setAll(value)}
          />
          <span>
            {!value
              ? "Only this call"
              : every
                ? `All ${count} calls`
                : `The ${count > 1 ? `${count} calls` : "call"} you can still change`}
          </span>
        </label>
      ))}
    </fieldset>
  );
}

/** Correct a meeting. A new time sends a message, and the window says so. */
function ChangeMeeting({
  reload,
  close,
  ...now
}: {
  meeting: Meeting;
  choice: Choice;
  change: NonNullable<Meeting["change"]>;
  reload: () => Promise<void>;
  close: () => void;
}) {
  // As it was when the window opened. Only what differs from that is sent, so that saving never
  // undoes what somebody else changed meanwhile.
  const [{ meeting, choice, change }] = useState(now);
  const before = dateTimeInput(meeting.starts);
  const [title, setTitle] = useState(meeting.title);
  const [starts, setStarts] = useState(before);
  const [entry, setEntry] = useState(change.entry);
  const [uri, setUri] = useState(change.join_uri ?? "");
  const [all, setAll] = useState(false);
  // While Google is still at it, a link of one's own would only be in the way.
  const typed = !all && change.join_uri !== null && meeting.status !== "queued";
  const calls = all ? choice.calls : [meeting];
  const told = invitedTo(calls);
  const differ = calls.some(
    (call) =>
      call.title !== meeting.title || call.change?.entry !== change.entry,
  );
  return (
    <FormDialog
      title="Change meeting"
      confirm="Save changes"
      close={close}
      save={async () => {
        const link = uri.trim();
        await api(`meetings/${meeting.id}/change`, okSchema, {
          all_calls: all,
          ...changedFields(
            { title: meeting.title, entry: change.entry },
            { title: title.trim(), entry },
          ),
          ...(starts !== before && { starts: collegeMoment(starts) }),
          ...(typed && link && link !== change.join_uri && { join_uri: link }),
        });
        await reread(reload);
      }}
    >
      <WhichCalls choice={choice} all={all} setAll={setAll} />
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
      {typed ? (
        <label className="field">
          Google Meet link
          <input
            type="url"
            required={!!change.join_uri}
            placeholder="https://meet.google.com/abc-defg-hij"
            value={uri}
            onChange={(event) => setUri(event.target.value)}
          />
        </label>
      ) : (
        entry && <EntryField value={entry} onChange={setEntry} />
      )}
      {differ && (
        <p className="muted">
          These calls differ. Each keeps what you do not change here.
        </p>
      )}
      {starts !== before && told > 0 && (
        <p className="muted" role="status">
          {all && "All calls move by the same time. "}
          The time is new, so {plural(told, "student gets", "students get")} a
          message.
        </p>
      )}
    </FormDialog>
  );
}

const invitedTo = (calls: Meeting[]) =>
  calls.reduce((sum, { invited }) => sum + (invited ?? 0), 0);

function CancelMeeting({
  meeting,
  choice,
  reload,
  close,
}: {
  meeting: Meeting;
  choice: Choice;
  reload: () => Promise<void>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  const [all, setAll] = useState(false);
  const { calls, several } = choice;
  const told = invitedTo(all ? calls : [meeting]);
  return (
    <FormDialog
      title={several ? "Cancel calls?" : "Cancel this meeting?"}
      confirm={
        !several
          ? "Cancel meeting"
          : all
            ? `Cancel ${plural(calls.length, "call")}`
            : "Cancel this call"
      }
      back="Keep meeting"
      danger
      ready={!!reason.trim()}
      close={close}
      save={async () => {
        await api(`meetings/${meeting.id}/cancel`, okSchema, {
          reason: reason.trim(),
          all_calls: all,
        });
        await reread(reload);
      }}
    >
      <WhichCalls choice={choice} all={all} setAll={setAll} />
      <p className="muted">
        {told > 0 &&
          `${plural(told, "student gets", "students get")} a message with your reason. `}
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
  calls,
  connection,
  busy,
  act,
  join,
  reload,
  notice,
}: {
  meeting: Meeting;
  /** All calls of a divided meeting for staff, or this meeting alone. */
  calls: Meeting[];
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
  const today = isCurrent(meeting, now);
  const over = isOver(meeting, now);
  const [shown, setShown] = useState<"change" | "cancel" | null>(null);
  const { change } = meeting;
  // Django leaves out the same calls: those that took place, and those of other staff.
  const left = calls.filter((call) => call.change && !hasEnded(call, now));
  const choice = {
    calls: left,
    several: left.some(({ id }) => id !== meeting.id),
    every: left.length === calls.length,
  };
  const audience = shortAudience(meeting.audience);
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
              <p className="post-byline">
                For {audience}
                {calls.length > 1 && `, one of ${calls.length} calls`}
              </p>
              <When meeting={meeting} day />
            </div>
            <span className="post-art">
              <PageDrawing view="meetings" />
            </span>
          </div>
        </header>
        <div className="post-text meeting-text">
          {notice}
          {calls.length > 1 && (
            <CallList
              calls={calls}
              shown={meeting.id}
              busy={busy}
              join={join}
            />
          )}
          {meeting.cancelled ? (
            <section className="called-off">
              <h2>This meeting is cancelled</h2>
              <p>{meeting.cancel_reason}</p>
            </section>
          ) : (
            calls.length < 2 && (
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
            )
          )}
          {looksAfter(meeting) &&
            (!meeting.cancelled || meeting.conferences.length > 0) && (
              <StaffTools
                meeting={meeting}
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
                {lacksLink(meeting) && (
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
              <dd>{audience}</dd>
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
          choice={choice}
          change={change}
          reload={reload}
          close={() => setShown(null)}
        />
      )}
      {change && shown === "cancel" && (
        <CancelMeeting
          meeting={meeting}
          choice={choice}
          reload={reload}
          close={() => setShown(null)}
        />
      )}
    </div>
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
  const missed = !!useMissed();
  const [returned] = useState(() => params.get("google"));
  const [meetings, setMeetings] = useState<Meeting[] | null>(() =>
    visited("meetings", meetingsSchema),
  );
  const [connection, setConnection] = useState<GoogleStatus | null>(() =>
    visited("google/status", googleStatusSchema),
  );
  const [failed, setFailed] = useState("");
  // What was said on one page is not about the next one.
  const [message, setSaid] = useState({
    text: returned === "connected" ? "The Google account is connected." : "",
    on: chosen,
  });
  if (message.text && message.on !== chosen) setSaid({ text: "", on: chosen });
  const setMessage = (text: string) => setSaid({ text, on: chosen });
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
    if (status.connection_error)
      setSaid({ text: status.connection_error, on: null });
  }, []);
  const load = useCallback(() => {
    void reload().then(
      () => wasRead(reload),
      (e) => setFailed(errorText(e)),
    );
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

  const notice = message.text && (
    <p role="status" className="notice">
      {message.text}
    </p>
  );
  const meeting = meetings?.find(({ id }) => id === chosen);
  if (meeting && connection)
    return (
      <MeetingPage
        key={meeting.id}
        meeting={meeting}
        calls={
          meeting.group
            ? meetings!
                .filter(({ group }) => group === meeting.group)
                .sort((a, b) => at(a) - at(b) || a.id - b.id)
            : [meeting]
        }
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
      {chosen && meetings && !missed && (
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
              {!creating && <Plus size={17} aria-hidden="true" />}
              {creating ? "Close" : "Create meeting"}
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
        <CreateMeeting
          connection={connection}
          busy={busy}
          run={act}
          created={async (id) => {
            await reread(reload);
            updatePortalParams({ new: null, meeting: String(id) });
          }}
        />
      )}
      {meetings && connection && (
        <MeetingList
          meetings={meetings}
          student={session.user?.category === "student"}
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
