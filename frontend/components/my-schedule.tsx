"use client";
import { useEffect, useState, type ReactNode } from "react";
import { api, okSchema } from "../lib/api";
import {
  addDays,
  classTitle,
  clockLabel,
  collegeToday,
  dayLabel,
  mondayOf,
  scheduleSchema,
  ZONE,
  type ClassRow,
  type Schedule,
  type WeekNote,
} from "../lib/documents";
import { LoadError } from "./interaction";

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

/** What staff told students about the newest timetable for these dates. */
export function StaffNote({ note }: { note: WeekNote }) {
  if (!note) return null;
  return (
    <div className="staff-note">
      <strong>
        Note from staff ·{" "}
        {new Date(note.published_at).toLocaleDateString("en-IN", {
          day: "numeric",
          month: "short",
          timeZone: ZONE,
        })}
      </strong>
      <p>{note.text}</p>
    </div>
  );
}

/** The signed-in student's exam seats and this week's classes from published documents. */
export function MySchedule() {
  const [week, setWeek] = useState(0);
  const [data, setData] = useState<Schedule | null>(null);
  const [error, setError] = useState("");
  async function load() {
    setError("");
    const monday = addDays(mondayOf(collegeToday()), week * 7);
    try {
      setData(await api(`my-schedule?week=${monday}`, scheduleSchema));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load.");
      return;
    }
    // Seeing the week counts as opening its timetable post. Reading still works if this fails.
    await api("my-schedule/open", okSchema, { week: monday }).catch(() => {});
  }
  useEffect(() => {
    void load();
  }, [week]);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!data) return <p role="status">Loading your schedule…</p>;
  return (
    <div className="stack my-schedule">
      {data.seats.length > 0 && (
        <section className="panel" aria-labelledby="my-seats-heading">
          <h2 id="my-seats-heading">Your exam seats</h2>
          <ul className="my-seats">
            {data.seats.map((s) => (
              <li key={s.starts + s.exam}>
                <strong>
                  Room {s.room} · {s.position}
                </strong>
                <span>
                  {s.exam} · {dayLabel(s.starts)}, {clockLabel(s.starts)}–
                  {clockLabel(s.ends)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="panel" aria-labelledby="my-week-heading">
        <div className="document-section-head">
          <h2 id="my-week-heading">
            Your classes ·{" "}
            {week === 0 ? "this week" : week === 1 ? "next week" : "last week"}
          </h2>
          <div className="document-publish-actions">
            <button
              type="button"
              className="button"
              disabled={week <= -1}
              onClick={() => setWeek(week - 1)}
            >
              Previous week
            </button>
            <button
              type="button"
              className="button"
              disabled={week >= 1}
              onClick={() => setWeek(week + 1)}
            >
              Next week
            </button>
          </div>
        </div>
        <StaffNote note={data.classes.note} />
        {!data.classes.sessions.length ? (
          <p className="empty">
            {data.classes.covered
              ? "You have no classes in this week."
              : "No timetable has been published for this week yet."}
          </p>
        ) : (
          <ClassDays sessions={data.classes.sessions} />
        )}
      </section>
    </div>
  );
}
