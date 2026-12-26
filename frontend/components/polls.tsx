import {
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
} from "react";
import { ArrowLeft, Check, Plus } from "lucide-react";
import { z } from "zod";
import { api, ApiError, okSchema, pollSchema, type Poll } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import {
  collegeDate,
  collegeMoment,
  collegeToday,
  dateTimeInput,
  typedMoment,
} from "../lib/documents";
import { mayLeave, openItem, returnToPortalList } from "../lib/portal-location";
import { plural } from "../lib/reports";
import { dayInText, dayName, Due } from "./announcements";
import { useUnsaved } from "../lib/unsaved";
import { reread } from "../lib/reread";
import { AudiencePicker } from "./audience-picker";
import { FirstItem, PlainRow } from "./first-item";
import { FormDialog, PageHeading, RestoredNote, usePage } from "./interaction";
import { PageDrawing } from "./signed-out";

const TILE = "#f0e6ff";
const hrefOf = (poll: Poll) => `${portalPaths.polls}?poll=${poll.id}`;
const closed = (poll: Poll) => Date.parse(poll.deadline) <= Date.now();
const waiting = (poll: Poll) => poll.eligible && !poll.voted && !closed(poll);
const byDeadline = (a: Poll, b: Poll) =>
  Date.parse(a.deadline) - Date.parse(b.deadline);

const closing = (poll: Poll) =>
  `${closed(poll) ? "Closed" : "Closes"} ${dayInText(poll.deadline)}`;
/** How the answers are kept, for whoever votes and for staff. */
const kept = (poll: Poll) =>
  poll.mode === "anonymous"
    ? "Anonymous"
    : poll.eligible
      ? "With your name"
      : "With names";
const about = (poll: Poll) =>
  `${plural(poll.options.length, "choice")}, ${kept(poll).toLowerCase()}`;

/** How long staff still have: "Open for 14 days", "Closes today" or "Closed". */
function left(poll: Poll) {
  if (closed(poll)) return "Closed";
  const days = Math.round(
    (Date.parse(collegeDate(poll.deadline)) - Date.parse(collegeToday())) /
      86_400_000,
  );
  return days > 0 ? `Open for ${plural(days, "day")}` : "Closes today";
}

/** What came out of a poll, in one line. */
function outcome(poll: Poll) {
  const { results } = poll;
  if (!results) return about(poll);
  if (results.suppressed)
    return poll.closed
      ? `No results, because fewer than ${poll.threshold} people voted`
      : closed(poll)
        ? "Open this poll again to see the result"
        : "Results appear when the poll closes";
  if (!results.total) return closed(poll) ? "Nobody voted" : "No votes yet";
  const most = Math.max(...results.counts);
  const top = poll.options.filter((_, i) => results.counts[i] === most);
  if (top.length > 1)
    return `${top.length} choices are tied with ${plural(most, "vote")} each`;
  return `${top[0]} ${closed(poll) ? "won" : "leads"} with ${most} of ${plural(results.total, "vote")}`;
}

function Rows({
  title,
  polls,
  detail,
  state,
  action,
}: {
  title: string;
  polls: Poll[];
  detail: (poll: Poll) => string;
  state: (poll: Poll) => ReactNode;
  action?: string;
}) {
  const page = usePage(polls, title);
  if (!polls.length) return null;
  return (
    <section>
      <h2>{title}</h2>
      {page.rows.map((poll) => (
        <PlainRow
          key={poll.id}
          title={poll.title}
          detail={detail(poll)}
          state={state(poll)}
          action={action}
          href={hrefOf(poll)}
          open={() => openItem(hrefOf(poll))}
        />
      ))}
      {page.more}
    </section>
  );
}

/** Every poll of this person: the one that closes first large, the other open ones, then the past. */
function PollList({ polls }: { polls: Poll[] }) {
  const [first, ...rest] = polls.filter(waiting).sort(byDeadline);
  const over = polls
    .filter((poll) => poll.eligible && !waiting(poll))
    .sort((a, b) => byDeadline(b, a));
  // Staff who manage polls also see the ones they are not asked to vote in.
  const managed = polls
    .filter((poll) => !poll.eligible)
    .sort((a, b) =>
      closed(a) === closed(b)
        ? byDeadline(a, b) * (closed(a) ? -1 : 1)
        : Number(closed(a)) - Number(closed(b)),
    );
  const voted = over.some((poll) => poll.voted);
  const missed = over.some((poll) => !poll.voted);
  return (
    <div className="first-list">
      {first ? (
        <FirstItem
          art={<PageDrawing view="polls" />}
          tile={TILE}
          label={rest.length ? "Closes first" : "Waiting for your vote"}
          title={first.title}
          facts={
            <>
              <span>{about(first)}</span>
              <Due at={first.deadline} closes />
            </>
          }
          action="Vote"
          href={hrefOf(first)}
          open={() => openItem(hrefOf(first))}
        />
      ) : (
        !managed.length && (
          <section className="first-none">
            <PageDrawing view="polls" />
            <div>
              <h2>Nothing to vote on</h2>
              <p>New polls from your college appear here.</p>
            </div>
          </section>
        )
      )}
      <Rows
        title={`${rest.length} more open ${rest.length === 1 ? "poll" : "polls"}`}
        polls={rest}
        detail={about}
        state={(poll) => <Due at={poll.deadline} closes />}
        action="Vote"
      />
      <Rows
        title={
          voted && missed ? "Voted and closed" : voted ? "Voted" : "Closed"
        }
        polls={over}
        detail={outcome}
        state={(poll) =>
          poll.voted ? (
            <span className="ack-done">
              <Check size={15} aria-hidden="true" /> Voted
            </span>
          ) : (
            closing(poll)
          )
        }
      />
      <Rows
        title="Polls you manage"
        polls={managed}
        detail={(poll) =>
          [poll.audience, about(poll)].filter(Boolean).join(", ")
        }
        state={closing}
      />
    </div>
  );
}

function Results({ poll }: { poll: Poll }) {
  const { results } = poll;
  if (!results || results.suppressed || !results.total)
    return <p className="poll-outcome">{outcome(poll)}.</p>;
  return (
    <section className="poll-results">
      <h2>
        {plural(results.total, "vote")}
        {!closed(poll) && " so far"}
      </h2>
      <ul>
        {poll.options.map((option, i) => (
          <li key={option}>
            <span>{option}</span>
            <strong>{results.counts[i]}</strong>
            <span className="poll-bar" aria-hidden="true">
              <span
                style={{
                  width: `${(results.counts[i] / results.total) * 100}%`,
                }}
              />
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** "8 people have voted", as far as this person may know. */
const voters = (poll: Poll) =>
  poll.change === "all"
    ? "Nobody has voted yet"
    : poll.results
      ? plural(poll.results.total, "person has voted", "people have voted")
      : "People have voted";

/** Correct an open poll: everything before the first vote, then only the deadline. */
function ChangePoll({
  poll,
  changed,
  close,
}: {
  poll: Poll;
  changed: () => Promise<void>;
  close: () => void;
}) {
  const [title, setTitle] = useState(poll.title);
  const [options, setOptions] = useState(poll.options.join("\n"));
  const [mode, setMode] = useState<string>(poll.mode);
  const [deadline, setDeadline] = useState(dateTimeInput(poll.deadline));
  const words = poll.change === "all";
  return (
    <FormDialog
      title="Change poll"
      confirm="Save changes"
      close={close}
      save={async () => {
        await api(`polls/${poll.id}/change`, okSchema, {
          deadline: typedMoment(deadline, poll.deadline),
          ...(words && {
            title: title.trim(),
            options: lines(options),
            mode,
          }),
        });
        await reread(changed);
      }}
    >
      {words ? (
        <>
          <label className="field">
            Question
            <input
              required
              maxLength={200}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label className="field">
            Options, one per line
            <textarea
              required
              rows={5}
              value={options}
              onChange={(event) => setOptions(event.target.value)}
            />
          </label>
          <AnswerPrivacy value={mode} onChange={setMode} />
        </>
      ) : (
        <p className="muted">
          {voters(poll)}, so only the deadline can change.
        </p>
      )}
      <label className="field">
        Closes at
        <input
          type="datetime-local"
          required
          value={deadline}
          onChange={(event) => setDeadline(event.target.value)}
        />
      </label>
    </FormDialog>
  );
}

/** The answers as they were typed, without empty lines. */
const lines = (options: string) =>
  options
    .split("\n")
    .map((option) => option.trim())
    .filter(Boolean);

function AnswerPrivacy({
  value,
  onChange,
}: {
  value: string;
  onChange: (mode: string) => void;
}) {
  return (
    <label className="field">
      Answer privacy
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="identified">Identified answers</option>
        <option value="anonymous">
          Anonymous answers, participation tracked
        </option>
      </select>
    </label>
  );
}

/**
 * One poll. Like a post, a wide screen has the answer beside the choices, and a phone keeps it at
 * the bottom of the screen.
 */
function PollPage({
  poll: given,
  next,
  offline,
  changed,
}: {
  poll: Poll;
  /** The other polls that wait for this person, soonest first. */
  next: Poll[];
  offline: boolean;
  changed: () => Promise<void>;
}) {
  // A vote from this page counts at once, also when the portal cannot be read again after it.
  const [voted, setVoted] = useState(false);
  const poll = voted ? { ...given, voted } : given;
  const form = useId();
  const heading = useId();
  const [choice, setChoice] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  // The button that was pressed is gone after voting, so focus moves to the result.
  useEffect(() => {
    if (saved) title.current?.focus();
  }, [saved]);
  const [shown, setShown] = useState<"change" | "close" | null>(null);
  const changeButton = (place: string) =>
    poll.change && (
      <button
        type="button"
        className={`button ${place}`}
        disabled={busy || offline}
        onClick={() => setShown("change")}
      >
        Change poll
      </button>
    );
  const open = waiting(poll);
  const privacy = `${poll.mode === "anonymous" ? "Staff can see that you voted, not what you chose." : "Staff can see your name and what you chose."} You cannot change your vote.`;

  async function vote(event: FormEvent) {
    event.preventDefault();
    if (choice === null || busy || offline) return;
    setBusy(true);
    setError("");
    try {
      await api(`polls/${poll.id}/vote`, okSchema, {
        choice,
        version: poll.version,
      });
      setVoted(true);
      setSaved(true);
      await reread(changed);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Your vote was not saved.");
      // A vote whose reply got lost is in all the same.
      const now = await api("polls", z.array(pollSchema)).catch(() => []);
      if (now.some(({ id, voted }) => id === poll.id && voted)) {
        setVoted(true);
        setSaved(true);
        if (!(e instanceof ApiError)) setError("");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="post-frame">
      <div className="post-page">
        <header
          className="post-top"
          style={{ "--band": TILE } as CSSProperties}
        >
          <button
            type="button"
            className="text-button"
            onClick={() => returnToPortalList(portalPaths.polls)}
          >
            <ArrowLeft size={17} aria-hidden="true" />
            Polls
          </button>
          <div className="post-heading">
            <div>
              <h1>{poll.title}</h1>
              <p className="post-byline">
                {kept(poll)}
                {closed(poll) && (
                  <>
                    <br />
                    {closing(poll)}
                  </>
                )}
              </p>
              {!closed(poll) && <Due at={poll.deadline} closes />}
            </div>
            <span className="post-art">
              <PageDrawing view="polls" />
            </span>
          </div>
        </header>
        <div className="post-text">
          {open ? (
            <form id={form} onSubmit={(event) => void vote(event)}>
              <fieldset className="poll-choices" disabled={busy}>
                <legend className="visually-hidden">{poll.title}</legend>
                {poll.options.map((option, i) => (
                  <label key={option}>
                    <input
                      type="radio"
                      name={form}
                      checked={choice === i}
                      onChange={() => setChoice(i)}
                    />
                    <span>{option}</span>
                  </label>
                ))}
              </fieldset>
            </form>
          ) : poll.results ? (
            <Results poll={poll} />
          ) : (
            <ul className="poll-options">
              {poll.options.map((option) => (
                <li key={option}>{option}</li>
              ))}
            </ul>
          )}
        </div>
        <aside aria-label="Your vote and details">
          <section
            className={`answer${open ? "" : " is-quiet"}${open || next.length ? " answer-bar" : ""}`}
            aria-labelledby={heading}
          >
            <div className="answer-heading">
              <h2 id={heading} ref={title} tabIndex={-1}>
                {poll.voted && <Check size={20} aria-hidden="true" />}
                {open ? (
                  <span className="poll-chosen">
                    {choice === null ? "Choose one" : poll.options[choice]}
                  </span>
                ) : poll.voted ? (
                  "Your vote is in"
                ) : poll.eligible ? (
                  "You did not vote"
                ) : (
                  left(poll)
                )}
              </h2>
              {!open && next.length > 0 && (
                <p className="muted small">
                  {plural(next.length, "more poll")} to vote in
                </p>
              )}
            </div>
            {open ? (
              <button
                form={form}
                className="button primary"
                disabled={choice === null || busy || offline}
              >
                {offline ? "Reconnect to vote" : "Submit vote"}
              </button>
            ) : (
              next.length > 0 && (
                <button
                  type="button"
                  className="button primary"
                  onClick={() => openItem(hrefOf(next[0]), true)}
                >
                  Next poll
                </button>
              )
            )}
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            {open && <p className="answer-note answer-wide">{privacy}</p>}
            {!poll.eligible && !closed(poll) && (
              <p className="answer-note">
                Only the people it was sent to can vote.
              </p>
            )}
            {changeButton("answer-wide")}
          </section>
          {open && <p className="answer-note answer-narrow">{privacy}</p>}
          {changeButton("answer-narrow")}
          <dl className="post-facts">
            <div>
              <dt>Answers</dt>
              <dd>{kept(poll)}</dd>
            </div>
            <div>
              <dt>For</dt>
              <dd>{poll.audience}</dd>
            </div>
            {closed(poll) && (
              <div>
                <dt>Closed</dt>
                <dd>{dayName(poll.deadline, "date")}</dd>
              </div>
            )}
          </dl>
          {poll.change && (
            <button
              type="button"
              className="text-button post-remove"
              disabled={busy || offline}
              onClick={() => setShown("close")}
            >
              Close now
            </button>
          )}
        </aside>
      </div>
      {poll.change && shown === "change" && (
        <ChangePoll
          poll={poll}
          changed={changed}
          close={() => setShown(null)}
        />
      )}
      {poll.change && shown === "close" && (
        <FormDialog
          title="Close this poll now?"
          confirm="Close poll"
          danger
          save={async () => {
            await api(`polls/${poll.id}/close`, okSchema, {});
            await reread(changed);
          }}
          close={() => setShown(null)}
        >
          <p className="muted">
            {voters(poll)}. Nobody can vote after this.{" "}
            {poll.mode === "anonymous"
              ? `Students see the result only if at least ${poll.threshold} people voted.`
              : "Students see the result."}{" "}
            This cannot be undone.
          </p>
        </FormDialog>
      )}
    </div>
  );
}

function PollCreator({ created }: { created: () => Promise<void> }) {
  const [title, setTitle] = useState("");
  const [options, setOptions] = useState("");
  const [mode, setMode] = useState("identified");
  const [audience, setAudience] = useState<string[]>([]);
  const [deadline, setDeadline] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  /**
   * Sending the same poll again, after a lost reply, must not open a second one. It is kept with what was
   * typed, because the reply may have been lost before a reload.
   */
  const [attempt, setAttempt] = useState({ key: "", id: "" });
  const work = useUnsaved(
    "poll:new",
    { title, options, mode, audience, deadline, attempt },
    (kept) => {
      setTitle(kept.title);
      setOptions(kept.options);
      setMode(kept.mode);
      setAudience(kept.audience);
      setDeadline(kept.deadline);
      setAttempt(kept.attempt);
    },
  );
  return (
    <form
      className="panel editor poll-creator"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        setBusy(true);
        setMessage("");
        try {
          const poll = {
            title,
            options: lines(options),
            mode,
            audience,
            deadline: collegeMoment(deadline),
          };
          const key = JSON.stringify(poll);
          const { id } =
            attempt.key === key ? attempt : { id: crypto.randomUUID() };
          setAttempt({ key, id });
          await api("polls", z.object({ id: z.number() }), {
            ...poll,
            operation: id,
          });
          work.saved();
          await created();
        } catch (e) {
          setMessage(e instanceof Error ? e.message : "Create failed.");
          setBusy(false);
        }
      }}
    >
      {work.restored && <RestoredNote startAgain={work.startAgain} />}
      <label className="field">
        Question
        <input
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          required
        />
      </label>
      <label className="field">
        Options, one per line
        <textarea
          value={options}
          onChange={(e) => setOptions(e.target.value)}
          required
        />
      </label>
      <AnswerPrivacy value={mode} onChange={setMode} />
      <AudiencePicker kind="poll" value={audience} onChange={setAudience} />
      <label className="field">
        Closes at
        <input
          type="datetime-local"
          value={deadline}
          onChange={(e) => setDeadline(e.target.value)}
          onInput={(e) => setDeadline(e.currentTarget.value)}
          required
        />
      </label>
      <p className="notice">
        After the first vote only the deadline can change. Students see the
        chosen privacy before they vote.
      </p>
      <button className="button primary" disabled={busy}>
        {busy ? "Opening…" : "Open poll"}
      </button>
      {message && (
        <p role="alert" className="error">
          {message}
        </p>
      )}
    </form>
  );
}

/** The Polls page, or the one poll that the address names. */
export function Polls({
  polls,
  chosen,
  ready,
  search,
  failed,
  offline,
  manage,
  changed,
}: {
  polls: Poll[];
  /** The poll in the address. */
  chosen: number | null;
  ready: boolean;
  /** What came of looking for the poll in the address, when it is not among these. */
  search: "looking" | "gone" | "failed";
  /** Shown when the polls could not be loaded. */
  failed: ReactNode;
  offline: boolean;
  manage: boolean;
  changed: () => Promise<void>;
}) {
  const [creating, setCreating] = useState(false);
  const poll = polls.find(({ id }) => id === chosen);
  if (poll)
    return (
      <PollPage
        // A corrected poll starts afresh, so that an old choice never counts for a new answer.
        key={`${poll.id}-${poll.version}`}
        poll={poll}
        next={polls
          .filter((other) => other.id !== poll.id && waiting(other))
          .sort(byDeadline)}
        offline={offline}
        changed={changed}
      />
    );
  if (chosen && search === "looking") return <p role="status">Loading poll…</p>;
  return (
    <>
      {chosen && ready && (
        <p className="notice">
          {search === "gone"
            ? "This poll is no longer available to you."
            : "This poll could not be loaded. Load the page again."}
        </p>
      )}
      <PageHeading
        title="Polls"
        actions={
          manage && (
            <button
              className="button primary"
              aria-expanded={creating}
              onClick={() => {
                if (mayLeave()) setCreating((shown) => !shown);
              }}
            >
              <Plus size={17} aria-hidden="true" />
              Create a poll
            </button>
          )
        }
      />
      {creating && (
        <PollCreator
          created={async () => {
            await reread(changed);
            setCreating(false);
          }}
        />
      )}
      {failed}
      {ready && <PollList polls={polls} />}
    </>
  );
}
