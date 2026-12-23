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
import { api, okSchema, type Poll } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import { openItem, returnToPortalList } from "../lib/portal-location";
import { plural } from "../lib/reports";
import { dayName, Due } from "./announcements";
import { AudiencePicker } from "./audience-picker";
import { FirstItem, PlainRow } from "./first-item";
import { PageHeading } from "./interaction";
import { PageDrawing } from "./signed-out";

const TILE = "#f0e6ff";
const hrefOf = (poll: Poll) => `${portalPaths.polls}?poll=${poll.id}`;
const closed = (poll: Poll) => Date.parse(poll.deadline) <= Date.now();
const waiting = (poll: Poll) => poll.eligible && !poll.voted && !closed(poll);
const byDeadline = (a: Poll, b: Poll) =>
  Date.parse(a.deadline) - Date.parse(b.deadline);

/** A day inside a sentence: "5 Dec", or "yesterday". */
const day = (value: string) =>
  dayName(value, "date").replace(/^[TY]/, (letter) => letter.toLowerCase());
const closing = (poll: Poll) =>
  `${closed(poll) ? "Closed" : "Closes"} ${day(poll.deadline)}`;
/** How the answers are kept, for whoever votes and for staff. */
const kept = (poll: Poll) =>
  poll.mode === "anonymous"
    ? "Anonymous"
    : poll.eligible
      ? "With your name"
      : "With names";
const about = (poll: Poll) =>
  `${plural(poll.options.length, "choice")}, ${kept(poll).toLowerCase()}`;

/** What came out of a poll, in one line. */
function outcome(poll: Poll) {
  const { results } = poll;
  if (!results) return about(poll);
  if (results.suppressed)
    return closed(poll)
      ? `No results, because fewer than ${poll.threshold} people voted`
      : `Results appear once ${poll.threshold} people have voted`;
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
  if (!polls.length) return null;
  return (
    <section>
      <h2>{title}</h2>
      {polls.map((poll) => (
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

/**
 * One poll. Like a post, a wide screen has the answer beside the choices, and a phone keeps it at
 * the bottom of the screen.
 */
function PollPage({
  poll,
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
  const open = waiting(poll);
  const privacy = `${poll.mode === "anonymous" ? "Staff can see that you voted, not what you chose." : "Staff can see your name and what you chose."} You cannot change your vote.`;

  async function vote(event: FormEvent) {
    event.preventDefault();
    if (choice === null || busy || offline) return;
    setBusy(true);
    setError("");
    try {
      await api(`polls/${poll.id}/vote`, okSchema, { choice });
      await changed();
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Your vote was not saved.");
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
                  "Not sent to you"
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
            {!poll.eligible && (
              <p className="answer-note">
                Only the people it was sent to can vote.
              </p>
            )}
          </section>
          {open && <p className="answer-note answer-narrow">{privacy}</p>}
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
        </aside>
      </div>
    </div>
  );
}

function PollCreator({ created }: { created: () => void }) {
  const [title, setTitle] = useState("");
  const [options, setOptions] = useState("");
  const [mode, setMode] = useState("identified");
  const [audience, setAudience] = useState<string[]>([]);
  const [deadline, setDeadline] = useState("");
  const [message, setMessage] = useState("");
  return (
    <form
      className="panel editor poll-creator"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await api("polls", z.object({ id: z.number() }), {
            title,
            options: options.split("\n"),
            mode,
            audience,
            deadline: new Date(deadline).toISOString(),
          });
          created();
        } catch (e) {
          setMessage(e instanceof Error ? e.message : "Create failed.");
        }
      }}
    >
      <label className="field">
        Question
        <input
          value={title}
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
      <label className="field">
        Answer privacy
        <select value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="identified">Identified answers</option>
          <option value="anonymous">
            Anonymous answers, participation tracked
          </option>
        </select>
      </label>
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
        Privacy mode is locked when the poll opens. Students will see the chosen
        mode before voting.
      </p>
      <button className="button primary">Open poll</button>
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
  failed,
  offline,
  manage,
  changed,
}: {
  polls: Poll[];
  /** The poll in the address. */
  chosen: number | null;
  ready: boolean;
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
        key={poll.id}
        poll={poll}
        next={polls
          .filter((other) => other.id !== poll.id && waiting(other))
          .sort(byDeadline)}
        offline={offline}
        changed={changed}
      />
    );
  return (
    <>
      {chosen && ready && (
        <p className="notice">This poll is no longer available to you.</p>
      )}
      <PageHeading
        title="Polls"
        actions={
          manage && (
            <button
              className="button primary"
              aria-expanded={creating}
              onClick={() => setCreating((shown) => !shown)}
            >
              <Plus size={17} aria-hidden="true" />
              Create a poll
            </button>
          )
        }
      />
      {creating && (
        <PollCreator
          created={() => {
            setCreating(false);
            void changed();
          }}
        />
      )}
      {failed}
      {ready && <PollList polls={polls} />}
    </>
  );
}
