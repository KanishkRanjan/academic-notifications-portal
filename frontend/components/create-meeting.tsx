"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { api } from "../lib/api";
import { students } from "../lib/audiences";
import {
  clockLabel,
  collegeMoment,
  collegeToday,
  wholeMoment,
} from "../lib/documents";
import {
  meetingPlanSchema,
  shortAudience,
  type GoogleStatus,
  type MeetingPlan,
} from "../lib/meetings";
import { useUnsaved } from "../lib/unsaved";
import { AudiencePicker } from "./audience-picker";
import { RestoredNote } from "./interaction";

const MINUTE = 60_000;
type Entry = "open" | "invited";

const minutesOf = (clock: string) => {
  const [hours, minutes] = clock.split(":").map(Number);
  return hours * 60 + minutes;
};
const later = (value: string, minutes: number) =>
  new Date(Date.parse(value) + minutes * MINUTE).toISOString();

/** Who gets into the call without asking. */
export function EntryField({
  value,
  onChange,
}: {
  value: Entry;
  onChange: (entry: Entry) => void;
}) {
  return (
    <fieldset className="field entry-field">
      <legend>Who can join?</legend>
      {(
        [
          ["open", "Anyone with the link", ""],
          [
            "invited",
            "Only invited students",
            "With their college Google account. Everybody else has to ask in the call.",
          ],
        ] as const
      ).map(([entry, label, help]) => (
        <label key={entry} className="choice">
          <input
            type="radio"
            name="entry"
            checked={value === entry}
            onChange={() => onChange(entry)}
          />
          <span>
            {label}
            {help && <small>{help}</small>}
          </span>
        </label>
      ))}
    </fieldset>
  );
}

/** The calls of a divided meeting by time. Pressing a time changes it. */
function Calls({
  plan,
  minutes,
  timed,
  ready,
  move,
}: {
  plan: MeetingPlan;
  minutes: number | null;
  /** Whether the start is known, so that the times mean something. */
  timed: boolean;
  /** Not while the times still belong to an earlier start: moving one keeps all others as shown. */
  ready: boolean;
  move: (index: number, starts: string) => void;
}) {
  const [editing, setEditing] = useState<number | null>(null);
  return (
    <ol className="call-plan">
      {plan.calls.map((call, index) => {
        const clock = clockLabel(call.starts);
        return (
          <li key={index}>
            {!timed ? (
              <span className="muted">Call {index + 1}</span>
            ) : editing === index ? (
              <input
                type="time"
                aria-label={`Start of call ${index + 1}`}
                defaultValue={clock}
                autoFocus
                onBlur={(event) => {
                  const typed = event.target.value;
                  setEditing(null);
                  if (typed && typed !== clock)
                    move(
                      index,
                      later(call.starts, minutesOf(typed) - minutesOf(clock)),
                    );
                }}
                onKeyDown={(event) => {
                  if (event.key !== "Enter") return;
                  event.preventDefault();
                  event.currentTarget.blur();
                }}
              />
            ) : (
              <button
                type="button"
                className="text-button"
                disabled={!ready}
                aria-label={`${clock}, change the start of call ${index + 1}`}
                onClick={() => setEditing(index)}
              >
                {clock}
                {minutes && ` to ${clockLabel(later(call.starts, minutes))}`}
              </button>
            )}
            <span>{shortAudience(call.audience)}</span>
            <span
              className={
                call.overlaps || call.students > plan.limit
                  ? "is-over"
                  : "muted"
              }
            >
              {students(call.students)}
              {call.students > plan.limit && ", too many"}
              {call.overlaps && ", overlaps"}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function CreateMeeting({
  connection,
  busy,
  run,
  created,
}: {
  connection: GoogleStatus;
  busy: boolean;
  run: (work: () => Promise<string | void>) => Promise<void>;
  created: (id: number) => Promise<void>;
}) {
  const { automatic } = connection;
  const [title, setTitle] = useState("");
  const [audience, setAudience] = useState<string[]>([]);
  const [starts, setStarts] = useState("");
  const [entry, setEntry] = useState<Entry>("open");
  const [ownLink, setOwn] = useState(!automatic);
  // The Google account can go away while this window is open.
  const own = ownLink || !automatic;
  const [uri, setUri] = useState("");
  // Without a choice, Campus divides a meeting only when the students do not fit.
  const [divide, setDivide] = useState<MeetingPlan["divide"] | null>(null);
  const [together, setTogether] = useState(false);
  const [minutes, setMinutes] = useState(15);
  const [gap, setGap] = useState(5);
  const [times, setTimes] = useState<string[] | null>(null);
  const [found, setFound] = useState<{ for: string; plan: MeetingPlan }>();
  const [problem, setProblem] = useState("");
  // Counts up to read the calls once more.
  const [round, setRound] = useState(0);
  // The same id for a second try, also after a reload, so that a lost answer never makes two meetings.
  const [operation, setOperation] = useState("");
  const work = useUnsaved(
    "meeting:new",
    {
      title,
      audience,
      starts,
      entry,
      own,
      uri,
      divide,
      together,
      minutes,
      gap,
      times,
      operation,
    },
    (kept) => {
      setTitle(kept.title);
      setAudience(kept.audience);
      setStarts(kept.starts);
      setEntry(kept.entry);
      setOwn(kept.own);
      setUri(kept.uri);
      setDivide(kept.divide);
      setTogether(kept.together);
      setMinutes(kept.minutes);
      setGap(kept.gap);
      setTimes(kept.times);
      setOperation(kept.operation);
    },
  );
  const change =
    <T,>(set: (value: T) => void, keepTimes = false) =>
    (value: T) => {
      set(value);
      setOperation("");
      if (!keepTimes) setTimes(null);
    };

  const moment = wholeMoment(starts);
  const asked = JSON.stringify({
    audience,
    // The sizes are shown before a start is chosen. A morning always has room for many calls.
    starts: moment ?? `${collegeToday()}T00:00:00Z`,
    divide,
    minutes: together ? null : minutes,
    gap,
    times,
  });
  const request = `${round} ${asked}`;
  const wanted = !own && audience.length > 0;
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    const timer = setTimeout(() => {
      api("meetings/plan", meetingPlanSchema, JSON.parse(asked))
        .then((plan) => {
          if (!current) return;
          setFound({ for: request, plan });
          setProblem("");
          // The batches changed, so the times that staff set belong to other calls.
          setTimes((set) =>
            set && set.length !== plan.calls.length ? null : set,
          );
        })
        .catch((error) => {
          if (current)
            setProblem(
              error instanceof Error ? error.message : "The request failed.",
            );
        });
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [asked, request, wanted]);

  // While the next plan is on its way the last one stays, so that the page does not jump.
  const plan = wanted
    ? found && {
        ...found.plan,
        calls: found.plan.calls.map((call, index) => ({
          ...call,
          starts: times?.[index] ?? call.starts,
        })),
      }
    : undefined;
  const settled = !wanted || found?.for === request;
  const many = !!plan && plan.calls.length > 1;
  const over = !!plan && plan.students > plan.limit;
  const asks = !!plan && (over || divide !== null);
  const length = many && !together ? minutes : null;
  const order = plan ? plan.calls.map((call) => call.starts).sort() : [];
  const last = order.at(-1);

  return (
    <form
      className="panel editor meeting-creator"
      onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          const id = operation || crypto.randomUUID();
          setOperation(id);
          const made = await api("meetings", z.object({ id: z.number() }), {
            operation: id,
            title,
            audience,
            starts: collegeMoment(starts),
            ...(own
              ? { mode: "link", join_uri: uri.trim() }
              : {
                  mode: "create",
                  entry,
                  divide: plan?.divide,
                  minutes: length,
                  gap,
                  times: many ? plan.calls.map((call) => call.starts) : null,
                }),
          }).catch((error) => {
            // The calls that are shown may be why, for example when a batch was added.
            setRound((count) => count + 1);
            throw error;
          });
          work.saved();
          await created(made.id);
        });
      }}
    >
      {work.restored && <RestoredNote startAgain={work.startAgain} />}
      <label className="field">
        Title
        <input
          required
          maxLength={200}
          value={title}
          onChange={(event) => change(setTitle, true)(event.target.value)}
        />
      </label>
      <AudiencePicker
        kind="meeting"
        label="For"
        value={audience}
        onChange={(keys) => {
          change(setAudience)(keys);
          setDivide(null);
        }}
      />
      <label className="field">
        Starts
        <input
          type="datetime-local"
          required
          value={starts}
          onChange={(event) => change(setStarts)(event.target.value)}
        />
      </label>
      {own ? (
        <label className="field">
          Google Meet link
          <input
            type="url"
            required
            value={uri}
            onChange={(event) => change(setUri, true)(event.target.value)}
            placeholder="https://meet.google.com/abc-defg-hij"
          />
          {!automatic && (
            <small>
              Campus cannot make links yet, because no Google account for
              meetings is connected.
            </small>
          )}
        </label>
      ) : (
        <EntryField value={entry} onChange={change(setEntry, true)} />
      )}
      {asks && plan && (
        <section className="call-box" aria-label="Calls">
          <p role="status">
            {over && (
              <strong>
                {students(plan.students)} do not fit in one call of {plan.limit}
                .{" "}
              </strong>
            )}
            {many
              ? `Campus makes ${plan.calls.length} calls, ${
                  together
                    ? "all at the same time"
                    : moment && last
                      ? `one after another, from ${clockLabel(order[0])} to ${clockLabel(later(last, minutes))}`
                      : "one after another"
                }.`
              : over &&
                `About ${plan.students - plan.limit} of them cannot join.`}
          </p>
          <div className="call-choices">
            <label className="field">
              In one call
              <select
                value={plan.divide}
                onChange={(event) =>
                  change(setDivide)(event.target.value as MeetingPlan["divide"])
                }
              >
                <option value="fit">As many batches as fit</option>
                <option value="batch">One batch</option>
                <option value="lab">One lab group</option>
                <option value="all">Everyone</option>
              </select>
            </label>
            {many && (
              <label className="field">
                When
                <select
                  value={together ? "together" : "after"}
                  onChange={(event) =>
                    change(setTogether)(event.target.value === "together")
                  }
                >
                  <option value="after">One after another</option>
                  <option value="together">At the same time</option>
                </select>
              </label>
            )}
            {length && (
              <>
                <label className="field">
                  Each call
                  <select
                    value={minutes}
                    onChange={(event) =>
                      change(setMinutes)(Number(event.target.value))
                    }
                  >
                    {[10, 15, 20, 30, 45, 60, 90].map((value) => (
                      <option key={value} value={value}>
                        {value} minutes
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Gap
                  <select
                    value={gap}
                    onChange={(event) =>
                      change(setGap)(Number(event.target.value))
                    }
                  >
                    {[0, 5, 10, 15, 30].map((value) => (
                      <option key={value} value={value}>
                        {value ? `${value} minutes` : "No gap"}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            )}
          </div>
          {many && (
            <>
              <Calls
                plan={plan}
                minutes={length}
                timed={!!moment}
                ready={settled || times !== null}
                move={(index, value) => {
                  const next = plan.calls.map((call) => call.starts);
                  next[index] = value;
                  setTimes(next);
                  setOperation("");
                }}
              />
              {moment && (
                <p className="muted small" role="status">
                  {plan.calls.some((call) => call.overlaps)
                    ? "A call that overlaps starts before another one is over, so nobody can be in both."
                    : "Press a time to change it."}
                </p>
              )}
            </>
          )}
        </section>
      )}
      {wanted && problem && (
        <p className="error" role="alert">
          {problem}{" "}
          <button
            type="button"
            className="text-button"
            onClick={() => setRound((count) => count + 1)}
          >
            Try again
          </button>
        </p>
      )}
      <div className="creator-end">
        <button
          className="button primary"
          disabled={busy || !settled || (wanted && !!problem)}
        >
          {busy ? "Creating…" : "Create meeting"}
        </button>
        {!own && plan && !asks && plan.students > 1 && (
          <button
            type="button"
            className="text-button"
            onClick={() => change(setDivide)("batch")}
          >
            Divide into several calls
          </button>
        )}
        {automatic && (
          <button
            type="button"
            className="text-button"
            onClick={() => change(setOwn)(!own)}
          >
            {own ? "Let Campus make the link" : "Use my own Meet link"}
          </button>
        )}
      </div>
    </form>
  );
}
