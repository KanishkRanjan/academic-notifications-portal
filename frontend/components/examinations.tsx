import { useCallback, useEffect, useState } from "react";
import { visited } from "../lib/visited";
import { api, type Post } from "../lib/api";
import {
  clockLabel,
  collegeDate,
  collegeToday,
  scheduleSchema,
  ZONE,
  type Schedule,
} from "../lib/documents";
import { AnnouncementRow } from "./announcements";
import { LoadError, useNow } from "./interaction";
import { PostIcon } from "./post-icon";

type Seat = Schedule["seats"][number];

const part = (value: string, options: Intl.DateTimeFormatOptions) =>
  new Date(value).toLocaleDateString("en-IN", { ...options, timeZone: ZONE });

/** One exam. On its day the row is a blue band from edge to edge, until the exam ends. */
function Exam({ seat, now }: { seat: Seat; now: number }) {
  const started = Date.parse(seat.starts) <= now;
  const today = started || collegeDate(seat.starts) === collegeToday();
  return (
    <li className={`exam-row${today ? " today" : ""}`}>
      <time className="exam-date" dateTime={seat.starts}>
        <strong>{part(seat.starts, { day: "numeric" })}</strong>{" "}
        {part(seat.starts, { month: "short" })}
      </time>
      <div>
        <h3>{seat.exam}</h3>
        <p>
          {today ? (
            <strong>{started ? "Going on now" : "Today"}</strong>
          ) : (
            part(seat.starts, { weekday: "short" })
          )}
          ,{" "}
          <span className="exam-time">
            {clockLabel(seat.starts)}–{clockLabel(seat.ends)}
          </span>
        </p>
      </div>
      <div className="exam-seat">
        <strong>Room {seat.room}</strong>
        <p>{seat.position}</p>
      </div>
    </li>
  );
}

/** The signed-in student's own exams and seats, from the published seating plans. */
function YourExams() {
  const now = useNow();
  const [seats, setSeats] = useState<Seat[] | null>(
    () => visited("my-schedule", scheduleSchema)?.seats ?? null,
  );
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setSeats((await api("my-schedule", scheduleSchema)).seats);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your exams.");
    }
  }, []);
  useEffect(() => {
    void load();
    // A room can change while the page stays open, so coming back to it reads the seats again.
    const onReturn = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", onReturn);
    return () => document.removeEventListener("visibilitychange", onReturn);
  }, [load]);
  const ahead = seats?.filter((seat) => Date.parse(seat.ends) > now);
  return (
    <section aria-labelledby="your-exams-heading">
      <div className="section-heading">
        <h2 id="your-exams-heading">Your exams</h2>
      </div>
      {error && <LoadError message={error} retry={() => void load()} />}
      {!ahead ? (
        !error && <p role="status">Loading your exams…</p>
      ) : ahead.length ? (
        <ul className="exam-rows">
          {ahead.map((seat) => (
            <Exam key={seat.starts + seat.exam} seat={seat} now={now} />
          ))}
        </ul>
      ) : (
        <div className="exam-none">
          <PostIcon name="calendar" />
          <div>
            <h3>No exam seats yet</h3>
            <p>
              Your date, room and seat show here when the exam office publishes
              the seating plan. We will notify you too.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

/** A student's own exams first, then the exam notices everyone can read. */
export function Examinations({
  notices,
  reader,
  signIn,
  open,
}: {
  notices: Post[];
  reader: "student" | "staff" | "guest";
  signIn: () => void;
  open: (post: Post) => void;
}) {
  return (
    <div className="examinations">
      {reader === "student" && <YourExams />}
      {reader === "guest" && (
        <section className="exam-sign-in" aria-labelledby="exam-sign-in">
          <div>
            <h2 id="exam-sign-in">Where do you sit?</h2>
            <p>Sign in to see your exams, room and seat.</p>
          </div>
          <button type="button" className="button primary" onClick={signIn}>
            Sign in
          </button>
        </section>
      )}
      <section aria-labelledby="exam-notices-heading">
        <div className="section-heading">
          <h2 id="exam-notices-heading">Exam notices</h2>
        </div>
        {notices.length ? (
          <div className="announcement-list">
            {notices.map((post) => (
              <AnnouncementRow
                key={post.revision_id}
                post={post}
                onExams
                highlighted={false}
                showDate={false}
                open={() => open(post)}
              />
            ))}
          </div>
        ) : (
          <p className="muted">No exam notices yet.</p>
        )}
      </section>
    </div>
  );
}
