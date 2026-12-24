"use client";
import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import {
  addDays,
  clockLabel,
  collegeDate,
  dateLabel,
  dayLabel,
  roomLabel,
  type HolidayDay,
  type Schedule,
} from "../lib/documents";
import { Dialog } from "./interaction";
import { SUBJECT_TILES, EXAM_TILE, PostArt } from "./post-art";

type Entry = {
  key: string;
  date: string;
  /** Minutes after midnight in the college's time zone. */
  start: number;
  end: number;
  starts: string;
  ends: string;
  kind: string;
  name: string;
  room: string;
  seat?: string;
  tile: string;
};
/** An entry with its place beside the ones it clashes with. */
type Placed = Entry & { lane: number; lanes: number; over: boolean };

const AXIS = 52;
/** The narrowest column in which a subject's name still fits without breaking. */
const COLUMN = 104;
/** The timeline is the same for every day and week. It gets longer only for a class outside these hours. */
const OPENS = 8;
const CLOSES = 20;
/** Pixels for one hour, for the week and for one day. An hour holds a name of two lines, or one. */
const WEEK_HOUR = 84;
const DAY_HOUR = 72;
/** How far a clash is moved to the right when it lies over the class that began before it. */
const STEP = 14;

const minutes = (value: string) => {
  const [hour, minute] = clockLabel(value).split(":").map(Number);
  return (hour % 24) * 60 + minute;
};

let pen: CanvasRenderingContext2D | null | undefined;
/** How many lines a name takes in bold text of this size. */
function nameLines(name: string, size: number, width: number) {
  pen ??= document.createElement("canvas").getContext("2d");
  if (!pen) return 1;
  pen.font = `650 ${size}px ${getComputedStyle(document.body).fontFamily}`;
  let lines = 1;
  let line = "";
  // A line can end at a space or after a hyphen.
  for (const word of name.split(/(?<=[\s-])/)) {
    if (line && pen.measureText((line + word).trimEnd()).width > width) {
      lines += 1;
      line = word;
    } else line += word;
  }
  return lines;
}

/** Each subject keeps one colour. Two subjects share one only when there are more subjects than colours. */
function subjectTiles(names: string[]) {
  const tiles = new Map<string, string>();
  const used = new Set<number>();
  for (const name of [...new Set(names)].sort()) {
    let place =
      [...name].reduce(
        (sum, char) => (sum * 17 + char.charCodeAt(0)) % 9973,
        303,
      ) % SUBJECT_TILES.length;
    while (used.has(place) && used.size < SUBJECT_TILES.length)
      place = (place + 1) % SUBJECT_TILES.length;
    used.add(place);
    tiles.set(name, SUBJECT_TILES[place]);
  }
  return tiles;
}

/** A week's classes and exams, in the order they start. */
export function weekEntries(data: Schedule): Entry[] {
  const tiles = subjectTiles(data.classes.sessions.map((s) => s.subject));
  const entry = (starts: string, ends: string) => ({
    date: collegeDate(starts),
    start: minutes(starts),
    end: collegeDate(ends) > collegeDate(starts) ? 24 * 60 : minutes(ends),
    starts,
    ends,
  });
  return [
    ...data.classes.sessions.map((s) => ({
      ...entry(s.starts, s.ends),
      key: `class-${s.id}`,
      kind: s.kind,
      name: s.subject,
      room: roomLabel(s.rooms),
      tile: tiles.get(s.subject)!,
    })),
    ...data.exams.map((s) => ({
      ...entry(s.starts, s.ends),
      key: `exam-${s.starts}-${s.exam}`,
      kind: "Exam",
      name: s.exam,
      room: roomLabel([s.room]),
      seat: s.position,
      tile: EXAM_TILE,
    })),
  ].sort((a, b) => a.start - b.start || a.end - b.end);
}

/**
 * Gives entries that overlap a place in the same column: beside each other, or, where that
 * would be too narrow, the later one over the earlier one, whose name stays in view above it.
 */
function place(entries: Entry[], width: number): Placed[] {
  const placed: Placed[] = [];
  let group: Placed[] = [];
  let until = -1;
  const settle = () => {
    const lanes = Math.max(0, ...group.map((o) => o.lane)) + 1;
    const over =
      width / lanes < COLUMN &&
      group.every((a, index) =>
        group
          .slice(index + 1)
          .every(
            (b) =>
              b.start >= a.end || (b.lane > a.lane && b.start - a.start >= 25),
          ),
      );
    for (const item of group) Object.assign(item, { lanes, over });
  };
  for (const entry of entries) {
    if (entry.start >= until) {
      settle();
      group = [];
    }
    const taken = new Set(
      group.filter((o) => o.end > entry.start).map((o) => o.lane),
    );
    let lane = 0;
    while (taken.has(lane)) lane += 1;
    const item = { ...entry, lane, lanes: 1, over: false };
    group.push(item);
    placed.push(item);
    until = Math.max(...group.map((o) => o.end));
  }
  settle();
  return placed;
}

/** The hour from which a holiday has room for its name, before or after the exams of that day. */
function holidayAt(items: Entry[], first: number, last: number) {
  if (!items.length) return 0;
  const before = Math.min(...items.map((item) => item.start)) / 60 - first;
  const after = Math.max(...items.map((item) => item.end)) / 60 - first;
  return before >= last - first - after ? 0 : after;
}

/**
 * The week as a calendar: a column for each day, a line for each hour, and every class exactly
 * as long as it lasts. Pressing one shows all of it. Where the columns would be too narrow to
 * read, it shows one day, with a button for each of the others.
 */
export function WeekCalendar({
  monday,
  entries,
  holidays,
  now,
}: {
  monday: string;
  entries: Entry[];
  holidays: HolidayDay[];
  now: number;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const today = collegeDate(new Date(now));
  const days = Array.from({ length: 7 }, (_, day) => {
    const date = addDays(monday, day);
    return {
      date,
      items: entries.filter((entry) => entry.date === date),
      holiday: holidays.find((day) => day.date === date)?.name,
    };
  }).filter((day, index) => index < 5 || day.items.length > 0);
  const [open, setOpen] = useState<Entry | null>(null);
  const [chosen, setChosen] = useState(
    () =>
      (
        days.find((day) => day.date === today) ??
        days.find((day) => day.items.length) ??
        days[0]
      ).date,
  );

  const single = (width - AXIS) / days.length < COLUMN;
  const shown = single ? days.filter((day) => day.date === chosen) : days;
  const column = (width - AXIS) / shown.length;
  const hour = single ? DAY_HOUR : WEEK_HOUR;
  const first = Math.min(
    OPENS,
    ...entries.map((e) => Math.floor(e.start / 60)),
  );
  const clock = minutes(new Date(now).toISOString()) / 60;
  const last = Math.max(CLOSES, ...entries.map((e) => Math.ceil(e.end / 60)));

  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return;
    const measure = () => setWidth(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const name = (date: string, weekday: "short" | "long") =>
    date === today ? "Today" : dateLabel(date, { weekday });
  return (
    <div
      ref={root}
      className={`calendar${single ? " single" : ""}`}
      style={{ "--hour": `${hour}px`, "--axis": `${AXIS}px` } as CSSProperties}
    >
      {width > 0 && single && (
        <div
          className="calendar-days"
          role="group"
          aria-label="Day"
          style={{ "--days": days.length } as CSSProperties}
        >
          {days.map((day) => (
            <button
              key={day.date}
              type="button"
              aria-pressed={day.date === chosen}
              className={day.items.length ? undefined : "free"}
              aria-label={`${name(day.date, "long")}, ${dateLabel(day.date, { day: "numeric", month: "long" })}${day.holiday ? `, ${day.holiday}` : ""}${day.items.length ? "" : ", no classes"}`}
              onClick={() => setChosen(day.date)}
            >
              <span>{name(day.date, "short")}</span>
              <b>{Number(day.date.slice(8))}</b>
            </button>
          ))}
        </div>
      )}
      {width > 0 && (
        <div
          className="calendar-grid"
          style={{
            gridTemplateColumns: `var(--axis) repeat(${shown.length}, minmax(0, 1fr))`,
          }}
        >
          <div className="calendar-hours" aria-hidden="true">
            {Array.from({ length: last - first + 1 }, (_, row) => (
              <span key={row} style={{ "--at": row } as CSSProperties}>
                {String(first + row).padStart(2, "0")}:00
              </span>
            ))}
          </div>
          {shown.map((day) => (
            <section
              key={day.date}
              aria-labelledby={`day-${day.date}`}
              className={day.date === today ? "today" : undefined}
            >
              <h2
                id={`day-${day.date}`}
                className={single ? "visually-hidden" : undefined}
              >
                {name(day.date, "short")} <b>{Number(day.date.slice(8))}</b>
              </h2>
              {day.holiday && (
                <div
                  className="calendar-holiday"
                  style={
                    {
                      "--rows": last - first,
                      "--from": holidayAt(day.items, first, last),
                    } as CSSProperties
                  }
                >
                  <PostArt name="holiday" />
                  <strong>{day.holiday}</strong>
                  <span>No classes</span>
                </div>
              )}
              <ul style={{ "--rows": last - first } as CSSProperties}>
                {day.date === today && clock >= first && clock <= last && (
                  <li
                    className="calendar-now"
                    aria-hidden="true"
                    style={{ top: (clock - first) * hour }}
                  />
                )}
                {place(day.items, column).map((item, _, all) => {
                  const cover = item.over
                    ? all.find(
                        (o) =>
                          o.lane > item.lane &&
                          o.start < item.end &&
                          o.end > item.start,
                      )
                    : undefined;
                  return (
                    <Block
                      key={item.key}
                      item={item}
                      top={(item.start / 60 - first) * hour}
                      height={((item.end - item.start) / 60) * hour - 3}
                      seen={
                        (((cover?.start ?? item.end) - item.start) / 60) *
                          hour -
                        3
                      }
                      width={
                        item.over
                          ? column - item.lane * STEP
                          : column / item.lanes
                      }
                      single={single}
                      on={
                        now >= Date.parse(item.starts) &&
                        now < Date.parse(item.ends)
                      }
                      open={() => setOpen(item)}
                    />
                  );
                })}
              </ul>
              {single && !day.items.length && !day.holiday && (
                <p className="calendar-free">
                  No classes{" "}
                  {day.date === today
                    ? "today"
                    : `on ${name(day.date, "long")}`}
                </p>
              )}
            </section>
          ))}
        </div>
      )}
      {open && (
        <Dialog
          heading="calendar-entry"
          dismissOnBackdrop
          onDismiss={() => setOpen(null)}
        >
          <h2 id="calendar-entry">{open.name}</h2>
          <dl className="calendar-details">
            {[
              ["Kind", open.kind],
              ["Day", dayLabel(open.starts)],
              ["Time", `${clockLabel(open.starts)}–${clockLabel(open.ends)}`],
              ["Room", open.room.replace(/^Room (?=\d)/, "")],
              ["Seat", open.seat],
            ].map(
              ([label, value]) =>
                value && (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ),
            )}
          </dl>
          <div className="dialog-actions">
            <button
              type="button"
              className="button"
              data-initial-focus
              onClick={() => setOpen(null)}
            >
              Close
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}

/**
 * One class or exam. `seen` is the height that no later class covers. The name comes first,
 * then as much of the time, the room and the seat as fits.
 */
function Block({
  item,
  top,
  height,
  seen,
  width,
  single,
  on,
  open,
}: {
  item: Placed;
  top: number;
  height: number;
  seen: number;
  width: number;
  single: boolean;
  on: boolean;
  open: () => void;
}) {
  const start = clockLabel(item.starts);
  const time = `${start}–${clockLabel(item.ends)}`;
  const lines = Math.max(1, Math.floor((seen - 9) / 18));
  const name = Math.min(
    Math.max(1, lines - 1),
    nameLines(item.name, single ? 16 : 14, width - (single ? 21 : 14)),
  );
  const details = [`${single ? time : start} ${item.kind}`, item.room];
  if (item.seat) details.push(item.seat);
  const left = lines - name;
  if (details.length > left) details.shift();
  const shown = details.slice(0, Math.max(1, left));
  return (
    <li
      style={
        {
          top: top + 2,
          height,
          left: item.over
            ? item.lane * STEP + 1
            : `calc(${(100 / item.lanes) * item.lane}% + 1px)`,
          right: item.over
            ? 3
            : `calc(${100 - (100 / item.lanes) * (item.lane + 1)}% + ${item.lane + 1 === item.lanes ? 3 : 1}px)`,
          zIndex: item.lane + 1,
        } as CSSProperties
      }
    >
      <button
        type="button"
        className={`calendar-block${on ? " now" : ""}${item.over && item.lane ? " over" : ""}${lines === 1 ? " short" : ""}`}
        style={{ "--tile": item.tile, "--lines": name } as CSSProperties}
        aria-label={[
          item.name,
          item.kind,
          time,
          item.room,
          item.seat,
          on && "on now",
        ]
          .filter(Boolean)
          .join(", ")}
        onClick={open}
      >
        <strong>{item.name}</strong>
        {shown.map((text, index) => (
          <span
            key={text}
            style={
              {
                "--lines":
                  index + 1 === shown.length ? Math.max(1, left - index) : 1,
              } as CSSProperties
            }
          >
            {text}
          </span>
        ))}
        {single && on && width > 200 && <em>On now</em>}
      </button>
    </li>
  );
}
