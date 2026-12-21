"use client";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import {
  clockLabel,
  dayLabel,
  scheduleSchema,
  ZONE,
  type Schedule,
} from "../lib/documents";
import { LoadError } from "./interaction";

function monday(offsetWeeks: number) {
  const today = new Date(
    new Date().toLocaleString("en-US", { timeZone: ZONE }),
  );
  const day = (today.getDay() + 6) % 7;
  today.setDate(today.getDate() - day + offsetWeeks * 7);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`;
}

/** The signed-in student's exam seats and this week's classes from published documents. */
export function MySchedule() {
  const [week, setWeek] = useState(0);
  const [data, setData] = useState<Schedule | null>(null);
  const [error, setError] = useState("");
  async function load() {
    setError("");
    try {
      setData(await api(`my-schedule?week=${monday(week)}`, scheduleSchema));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load.");
    }
  }
  useEffect(() => {
    void load();
  }, [week]);
  if (error) return <LoadError message={error} retry={() => void load()} />;
  if (!data) return <p role="status">Loading your schedule…</p>;
  const days = new Map<string, Schedule["classes"]["sessions"]>();
  for (const s of data.classes.sessions) {
    const key = dayLabel(s.starts);
    days.set(key, [...(days.get(key) ?? []), s]);
  }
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
        {!days.size ? (
          <p className="empty">No classes published for this week.</p>
        ) : (
          [...days.entries()].map(([day, sessions]) => (
            <div key={day} className="my-day">
              <h3>{day}</h3>
              <ul>
                {sessions.map((s) => (
                  <li key={s.id}>
                    <span className="my-time">
                      {clockLabel(s.starts)}–{clockLabel(s.ends)}
                    </span>
                    <strong>
                      {s.subject} {s.kind}
                    </strong>
                    <span>
                      {s.rooms.length
                        ? `Room ${s.rooms.join(", ")}`
                        : "Room to be announced"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
