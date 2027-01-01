"use client";

import { useEffect, useState, type MouseEvent } from "react";
import { Pencil, Plus } from "lucide-react";
import type { z } from "zod";
import { api } from "../lib/api";
import {
  holidaysShown,
  addDays,
  classTitle,
  batchWeekSchema,
  clockLabel,
  collegeDaySchema,
  collegeToday,
  dateLabel,
  mondayOf,
  timetableDirectorySchema,
  validDate,
  type CollegeDay,
} from "../lib/documents";
import {
  updatePortalParams,
  usePortalLocation,
  usePortalTab,
} from "../lib/portal-location";
import { visited } from "../lib/visited";
import { addTimetablePath } from "../lib/content-navigation";
import { LoadError, SectionTabs, PageHeading } from "./interaction";
import {
  ClassDays,
  ClassItem,
  HolidayDays,
  StaffNote,
  Steps,
} from "./my-schedule";
import { changeTimetable } from "./timetables";

/**
 * Loads a route, keeping nothing from the previous one so old classes never sit under a new heading.
 * A route that was read before during this visit shows what it had until the new answer is here.
 */
export function useRoute<T>(route: string | null, schema: z.ZodType<T>) {
  const [reply, setReply] = useState<{
    route: string;
    data?: T;
    error?: string;
  } | null>(() => before(route, schema));
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!route) return;
    let active = true;
    setReply(before(route, schema));
    api(route, schema).then(
      (data) => active && setReply({ route, data }),
      (err: unknown) =>
        active &&
        setReply({
          route,
          error: err instanceof Error ? err.message : "Could not load.",
        }),
    );
    return () => {
      active = false;
    };
  }, [route, schema, attempt]);
  const current = reply?.route === route ? reply : null;
  return {
    data: current?.data,
    error: current?.error,
    retry: () => setAttempt((count) => count + 1),
  };
}

function before<T>(route: string | null, schema: z.ZodType<T>) {
  const data = route && visited(route, schema);
  return route && data ? { route, data } : null;
}

const views = [
  { id: "batch", label: "By batch" },
  { id: "college", label: "Whole college" },
] as const;

export function StaffClassCards({
  navigate,
}: {
  navigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  const [view, setView] = usePortalTab(
    "view",
    views.map((item) => item.id),
    "batch",
  );
  return (
    <section className="class-cards" aria-labelledby="class-cards-heading">
      <PageHeading
        id="class-cards-heading"
        title="Class card"
        help="Every batch’s classes, by week or for one day."
      />
      <SectionTabs
        label="Class card"
        items={[...views]}
        selected={view}
        onSelect={setView}
      >
        {view === "batch" ? (
          <BatchWeek navigate={navigate} />
        ) : (
          <CollegeDayView />
        )}
      </SectionTabs>
    </section>
  );
}

function BatchWeek({
  navigate,
}: {
  navigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  const [problem, setProblem] = useState("");
  const { params } = usePortalLocation();
  const directory = useRoute("timetables", timetableDirectorySchema);
  const batches = directory.data?.batches ?? [];
  const requested = params.get("batch");
  const batch = requested
    ? batches.find((item) => String(item.id) === requested)
    : batches[0];
  const thisWeek = mondayOf(collegeToday());
  const asked = validDate(params.get("week"));
  const week = asked ? mondayOf(asked) : thisWeek;
  const loaded = useRoute(
    batch ? `timetables/batch/${batch.id}?week=${week}` : null,
    batchWeekSchema,
  );

  if (directory.error)
    return <LoadError message={directory.error} retry={directory.retry} />;
  if (!directory.data) return <p role="status">Loading batches…</p>;
  if (!batches.length)
    return (
      <p className="empty">No batches are set up for this academic year.</p>
    );

  const years = [...new Set(batches.map((item) => item.year))];
  const found = loaded.data;
  const timetable = found?.timetable;
  const show = (id: number) => {
    setProblem("");
    updatePortalParams({ batch: String(id) });
  };
  const go = (date: string) =>
    updatePortalParams({ week: date === thisWeek ? null : date }, true);

  return (
    <div className="batch-page">
      <div className="batch-years" role="group" aria-label="Study year">
        {years.map((year) => (
          <button
            key={year}
            type="button"
            className="button"
            aria-pressed={batch?.year === year}
            onClick={() => show(batches.find((item) => item.year === year)!.id)}
          >
            Year {year}
          </button>
        ))}
      </div>
      {!batch ? (
        <p className="empty">
          This batch isn’t in the current academic year. Choose a year above.
        </p>
      ) : (
        <>
          <div className="batch-years" role="group" aria-label="Batch">
            {batches
              .filter((item) => item.year === batch.year)
              .map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="button"
                  aria-pressed={item.id === batch.id}
                  onClick={() => show(item.id)}
                >
                  Batch {item.name}
                </button>
              ))}
          </div>
          <section className="panel" aria-labelledby="batch-week-heading">
            <div className="document-section-head">
              <h2 id="batch-week-heading" aria-live="polite">
                {week === thisWeek ? "This week" : "Week"} ·{" "}
                {dateLabel(week, { day: "numeric", month: "short" })} –{" "}
                {dateLabel(addDays(week, 6), {
                  day: "numeric",
                  month: "short",
                  year: "numeric",
                })}
              </h2>
              <div className="week-tools">
                <Steps
                  unit="week"
                  today="This week"
                  back={() => go(addDays(week, -7))}
                  reset={() => go(thisWeek)}
                  next={() => go(addDays(week, 7))}
                />
                {found?.can_write &&
                  (timetable ? (
                    <button
                      type="button"
                      className="button"
                      onClick={() => {
                        setProblem("");
                        changeTimetable(timetable.id).catch((err: unknown) =>
                          setProblem(
                            err instanceof Error
                              ? err.message
                              : "Could not open the timetable.",
                          ),
                        );
                      }}
                    >
                      <Pencil size={16} aria-hidden="true" /> Change timetable
                    </button>
                  ) : (
                    <a
                      className="button primary"
                      href={addTimetablePath(batch.id)}
                      onClick={navigate}
                    >
                      <Plus size={16} aria-hidden="true" /> Add timetable
                    </a>
                  ))}
              </div>
            </div>
            {problem && (
              <p className="notice" role="alert">
                {problem}
              </p>
            )}
            {found && <StaffNote note={found.note} />}
            {found && <HolidayDays days={found.holidays} />}
            {loaded.error ? (
              <LoadError message={loaded.error} retry={loaded.retry} />
            ) : !found ? (
              <p role="status">Loading classes…</p>
            ) : found.sessions.length ? (
              <ClassDays
                sessions={found.sessions}
                note={(session) =>
                  session.labs.length > 0 && (
                    <span className="class-note">
                      Only {session.labs.join(", ")}
                    </span>
                  )
                }
              />
            ) : (
              !(
                found.covered && holidaysShown(week, found.holidays, []).length
              ) && (
                <p className="empty">
                  {found.covered
                    ? `Batch ${batch.name} has no classes`
                    : `No timetable has been published for Batch ${batch.name}`}{" "}
                  {week === thisWeek ? "this week" : "that week"}.
                </p>
              )
            )}
          </section>
        </>
      )}
    </div>
  );
}

function CollegeDayView() {
  const { params } = usePortalLocation();
  const today = collegeToday();
  const date = validDate(params.get("date")) ?? today;
  const byRoom = params.get("by") === "room";
  const { data, error, retry } = useRoute(
    `timetables/day?date=${date}`,
    collegeDaySchema,
  );
  const go = (value: string) =>
    updatePortalParams({ date: value === today ? null : value }, true);

  return (
    <div className="batch-page">
      <div className="class-day-tools">
        <label className="field">
          Day
          <input
            type="date"
            value={date}
            onChange={(event) => {
              const value = validDate(event.target.value);
              if (value) go(value);
            }}
          />
        </label>
        <Steps
          unit="day"
          today="Today"
          back={() => go(addDays(date, -1))}
          reset={() => go(today)}
          next={() => go(addDays(date, 1))}
        />
      </div>
      <div className="batch-years" role="group" aria-label="List classes">
        <button
          type="button"
          className="button"
          aria-pressed={!byRoom}
          onClick={() => updatePortalParams({ by: null }, true)}
        >
          By time
        </button>
        <button
          type="button"
          className="button"
          aria-pressed={byRoom}
          onClick={() => updatePortalParams({ by: "room" }, true)}
        >
          By room
        </button>
      </div>
      <section
        className="panel batch-page"
        aria-labelledby="college-day-heading"
      >
        <h2 id="college-day-heading" aria-live="polite">
          {dateLabel(date, {
            weekday: "long",
            day: "numeric",
            month: "long",
            year: "numeric",
          })}
        </h2>
        {error ? (
          <LoadError message={error} retry={retry} />
        ) : !data ? (
          <p role="status">Loading classes…</p>
        ) : data.holiday ? (
          <HolidayDays days={[{ date: data.date, name: data.holiday }]} />
        ) : (
          <>
            {data.missing.length > 0 && (
              <p className="notice">
                Not included, because they have no timetable on this day:{" "}
                {data.missing
                  .map((row) => `Year ${row.year} (${row.batches.join(", ")})`)
                  .join(", ")}
                .
              </p>
            )}
            {byRoom ? <ByRoom day={data} /> : <ByTime day={data} />}
          </>
        )}
      </section>
    </div>
  );
}

function ByTime({ day }: { day: CollegeDay }) {
  if (!day.sessions.length)
    return <p className="empty">No classes are listed for this day.</p>;
  return (
    <div className="my-day">
      <ul>
        {day.sessions.map((session) => (
          <ClassItem
            key={session.id}
            session={session}
            note={<Details day={day} session={session} />}
          />
        ))}
      </ul>
    </div>
  );
}

function ByRoom({ day }: { day: CollegeDay }) {
  const unplaced = day.sessions.filter((session) => !session.rooms.length);
  if (!day.rooms.length && !unplaced.length)
    return (
      <p className="empty">No rooms are listed in this week’s timetables.</p>
    );
  return (
    <div className="room-list">
      {day.rooms.map((room) => {
        const classes = day.sessions.filter((s) => s.rooms.includes(room));
        return (
          <div key={room} className="my-day room-row">
            <h3>Room {room}</h3>
            {classes.length ? (
              <ul>
                {classes.map((session) => (
                  <ClassItem
                    key={session.id}
                    session={session}
                    note={<Details day={day} session={session} room={room} />}
                  />
                ))}
              </ul>
            ) : (
              <p className="muted small">No classes listed</p>
            )}
          </div>
        );
      })}
      {unplaced.length > 0 && (
        <div className="my-day room-row">
          <h3>Room to be announced</h3>
          <ul>
            {unplaced.map((session) => (
              <ClassItem
                key={session.id}
                session={session}
                note={<Details day={day} session={session} />}
              />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Details({
  day,
  session,
  room,
}: {
  day: CollegeDay;
  session: CollegeDay["sessions"][number];
  room?: string;
}) {
  const others = session.overlaps
    .filter((overlap) => !room || overlap.room === room)
    .flatMap((overlap) => {
      const other = day.sessions.find((s) => s.id === overlap.session);
      return other ? [{ room: overlap.room, other }] : [];
    });
  return (
    <span className="class-note">
      {session.audience.join(", ")}
      {others.map(({ room: shared, other }) => (
        <span key={`${shared}-${other.id}`} className="room-overlap">
          Room {shared} also used by {classTitle(other.subject, other.kind)},{" "}
          {clockLabel(other.starts)}–{clockLabel(other.ends)}
        </span>
      ))}
    </span>
  );
}
