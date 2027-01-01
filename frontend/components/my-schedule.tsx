"use client";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { api, okSchema } from "../lib/api";
import {
  holidaysShown,
  addDays,
  classTitle,
  clockLabel,
  collegeToday,
  dateLabel,
  dayLabel,
  mondayOf,
  scheduleSchema,
  type ClassRow,
  type HolidayDay,
  type Schedule,
  type WeekNote,
} from "../lib/documents";
import { visited } from "../lib/visited";
import { NO_BATCH } from "../lib/next-classes";
import { LoadError, PageHeading } from "./interaction";
import { PageDrawing } from "./signed-out";
import { WeekCalendar, weekEntries } from "./week-calendar";

/** Classes grouped under the day they fall on. */
export function ClassDays<T extends ClassRow>({
  sessions,
  note,
}: {
  sessions: T[];
  note?: (session: T) => ReactNode;
}) {
  const days = new Map<string, T[]>();
  for (const s of sessions) {
    const key = dayLabel(s.starts);
    days.set(key, [...(days.get(key) ?? []), s]);
  }
  return [...days.entries()].map(([day, classes]) => (
    <div key={day} className="my-day">
      <h3>{day}</h3>
      <ul>
        {classes.map((s) => (
          <ClassItem key={s.id} session={s} note={note?.(s)} />
        ))}
      </ul>
    </div>
  ));
}

export function ClassItem({
  session,
  note,
}: {
  session: ClassRow;
  note?: ReactNode;
}) {
  return (
    <li>
      <span className="my-time">
        {clockLabel(session.starts)}–{clockLabel(session.ends)}
      </span>
      <strong>{classTitle(session.subject, session.kind)}</strong>
      <span>
        {session.rooms.length
          ? `Room ${session.rooms.join(", ")}`
          : "Room to be announced"}
      </span>
      {note}
    </li>
  );
}

/** The days of a week that are holidays, one line each. */
export function HolidayDays({ days }: { days: HolidayDay[] }) {
  return days.map(({ date, name }) => (
    <p key={date} className="holiday-line">
      <strong>{name}</strong>{" "}
      {dateLabel(date, { weekday: "long", day: "numeric", month: "short" })}, no
      classes
    </p>
  ));
}

/** What staff told students about the newest timetable for these dates. */
export function StaffNote({ note }: { note: WeekNote }) {
  if (!note) return null;
  return (
    <p className="staff-note">
      <strong>Note from staff</strong> {note.text}
    </p>
  );
}

const WEEKS = ["Last week", "This week", "Next week"];

/** The signed-in student's classes and exams for a week, from published documents. */
export function MySchedule() {
  const [week, setWeek] = useState(1);
  const [loaded, setLoaded] = useState<{ monday: string; data: Schedule }>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const monday = addDays(mondayOf(collegeToday()), (week - 1) * 7);
  // Never another week's classes under this week's name.
  const route = `my-schedule?week=${monday}`;
  const shown = useMemo(() => {
    if (loaded?.monday === monday) return loaded;
    const data = visited(route, scheduleSchema);
    return data ? { monday, data } : undefined;
  }, [loaded, monday, route]);
  const entries = useMemo(
    () => (shown ? weekEntries(shown.data) : []),
    [shown],
  );
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    // Staff may have published another timetable since.
    const back = () => {
      if (document.visibilityState === "visible")
        setAttempt((count) => count + 1);
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, []);
  useEffect(() => {
    let active = true;
    setError("");
    api(route, scheduleSchema).then(
      (data) => {
        if (!active) return;
        setLoaded({ monday, data });
        // Seeing the week counts as opening its timetable post. Reading still works if this fails.
        void api("my-schedule/open", okSchema, { week: monday }).catch(
          () => {},
        );
      },
      (err: unknown) =>
        active &&
        setError(err instanceof Error ? err.message : "Could not load."),
    );
    return () => {
      active = false;
    };
  }, [monday, route, attempt]);
  const holidays = holidaysShown(
    monday,
    shown?.data.classes.holidays ?? [],
    entries.map((entry) => entry.date),
  );
  // The portal names no week for a student who is in no batch.
  const placed = !shown || shown.data.classes.week_start !== null;
  const missing = !placed
    ? NO_BATCH
    : shown && !shown.data.classes.covered
      ? "No timetable has been published for this week yet."
      : "You have no classes in this week.";
  return (
    <section className="class-card" aria-labelledby="class-card-heading">
      <PageHeading
        id="class-card-heading"
        title="Class card"
        actions={
          <div className="week-switch" role="group" aria-label="Week">
            <button
              type="button"
              aria-label="Previous week"
              disabled={week === 0}
              onClick={() => setWeek(week - 1)}
            >
              <ChevronLeft size={20} aria-hidden="true" />
            </button>
            <strong aria-live="polite">{WEEKS[week]}</strong>
            <button
              type="button"
              aria-label="Next week"
              disabled={week === WEEKS.length - 1}
              onClick={() => setWeek(week + 1)}
            >
              <ChevronRight size={20} aria-hidden="true" />
            </button>
          </div>
        }
      />
      {error ? (
        <LoadError
          message={error}
          retry={() => setAttempt((count) => count + 1)}
        />
      ) : !shown ? (
        <p role="status">Loading your classes…</p>
      ) : (
        <>
          <StaffNote note={shown.data.classes.note} />
          {entries.length || holidays.length ? (
            <>
              {!shown.data.classes.sessions.length &&
                !(shown.data.classes.covered && holidays.length) && (
                  <p className="staff-note">{missing}</p>
                )}
              <WeekCalendar
                key={shown.monday}
                monday={shown.monday}
                entries={entries}
                holidays={holidays}
                now={now}
              />
            </>
          ) : (
            <div className="first-list">
              <section className="first-none">
                <PageDrawing view="timetable" />
                <div>
                  <h2>
                    {shown.data.classes.covered || !placed
                      ? "No classes"
                      : "No timetable yet"}
                  </h2>
                  <p>{missing}</p>
                </div>
              </section>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Go one week or day back or forward, or return to now. Leave out `back` or `next` at the end. */
export function Steps({
  unit,
  today,
  back,
  reset,
  next,
}: {
  unit: string;
  today: string;
  back?: () => void;
  reset: () => void;
  next?: () => void;
}) {
  return (
    <div className="week-moves">
      <button
        type="button"
        className="button icon-only"
        aria-label={`Previous ${unit}`}
        title={`Previous ${unit}`}
        disabled={!back}
        onClick={back}
      >
        <ChevronLeft size={18} aria-hidden="true" />
      </button>
      <button type="button" className="button" onClick={reset}>
        {today}
      </button>
      <button
        type="button"
        className="button icon-only"
        aria-label={`Next ${unit}`}
        title={`Next ${unit}`}
        disabled={!next}
        onClick={next}
      >
        <ChevronRight size={18} aria-hidden="true" />
      </button>
    </div>
  );
}
