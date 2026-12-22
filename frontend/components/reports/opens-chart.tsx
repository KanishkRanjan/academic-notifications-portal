"use client";
import { useEffect, useRef, useState } from "react";
import { day, moment, plural, type PostReport } from "../../lib/reports";

const HEIGHT = 170;
const PAD = { top: 26, right: 14, bottom: 26, left: 36 };

const REMINDED: Record<PostReport["reminders"][number]["kind"], string> = {
  staff: "Reminder from staff",
  due: "Automatic reminder before the deadline",
  late: "Automatic reminder after the deadline",
  weekly: "Weekly automatic reminder",
};
export function reminderLabel(reminder: PostReport["reminders"][number]) {
  return reminder.by ? `Reminder from ${reminder.by}` : REMINDED[reminder.kind];
}

/** How many students had opened a post by each hour or day, with reminders marked. */
export function OpensChart({
  timeline,
  reminders,
  sent,
}: {
  timeline: PostReport["timeline"];
  reminders: PostReport["reminders"];
  sent: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [active, setActive] = useState<number | null>(null);
  const { points, unit } = timeline;
  useEffect(() => {
    if (!box.current) return;
    const observer = new ResizeObserver(([entry]) =>
      setWidth(entry.contentRect.width),
    );
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  if (!points.length) return null;
  const step = unit === "hour" ? 3600000 : 86400000;
  const first = new Date(points[0].at).getTime();
  const inner = Math.max(0, width - PAD.left - PAD.right);
  const x = (slots: number) => PAD.left + (slots / points.length) * inner;
  const y = (value: number) =>
    PAD.top + (1 - value / Math.max(1, sent)) * (HEIGHT - PAD.top - PAD.bottom);
  // The count before anything happened, then the count at the end of each hour or day.
  const line = [0, ...points.map((p) => p.total)];
  const path = line.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("");
  const last = points[points.length - 1];
  const label = (at: string) => (unit === "hour" ? moment(at) : day(at));
  const marks = reminders.map((r) => ({
    ...r,
    slot: Math.min(
      points.length,
      Math.max(0, (new Date(r.at).getTime() - first) / step),
    ),
  }));
  const point = active === null ? null : points[active];
  const during =
    active === null
      ? []
      : marks.filter(
          (m) => Math.min(points.length - 1, Math.floor(m.slot)) === active,
        );
  const move = (index: number) =>
    setActive(Math.max(0, Math.min(points.length - 1, index)));
  const ticks = [...new Set([0, Math.round(sent / 2), sent])];
  return (
    <figure className="opens-chart">
      <figcaption>
        Students who had opened it, by {unit}
        {marks.length > 0 && ". Dashed lines mark reminders"}
      </figcaption>
      <div
        ref={box}
        className="opens-plot"
        role="img"
        tabIndex={0}
        aria-label={`${plural(last.total, "student")} of ${sent} had opened it by ${label(last.at)}. Use the arrow keys to read each ${unit}, or open the table below.`}
        onPointerMove={(e) => {
          const left = e.currentTarget.getBoundingClientRect().left;
          if (inner)
            move(
              Math.floor(
                ((e.clientX - left - PAD.left) / inner) * points.length,
              ),
            );
        }}
        onPointerLeave={() => setActive(null)}
        onBlur={() => setActive(null)}
        onKeyDown={(e) => {
          const change = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
          if (!change) return;
          e.preventDefault();
          move(
            active === null
              ? change > 0
                ? 0
                : points.length - 1
              : active + change,
          );
        }}
      >
        {width > 0 && (
          <svg width={width} height={HEIGHT} aria-hidden="true">
            {ticks.map((t) => (
              <g key={t}>
                <line
                  className="opens-grid"
                  x1={PAD.left}
                  x2={width - PAD.right}
                  y1={y(t)}
                  y2={y(t)}
                />
                <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
                  {t}
                </text>
              </g>
            ))}
            {marks.map((m) => (
              <line
                key={m.id}
                className="opens-reminder"
                x1={x(m.slot)}
                x2={x(m.slot)}
                y1={PAD.top - 8}
                y2={y(0)}
              />
            ))}
            <path
              className="opens-area"
              d={`${path}L${x(points.length)},${y(0)}L${x(0)},${y(0)}Z`}
            />
            <path className="opens-line" d={path} />
            <circle
              className="opens-dot"
              cx={x(active === null ? points.length : active + 1)}
              cy={y(point ? point.total : last.total)}
              r={5}
            />
            {point && (
              <line
                className="opens-cross"
                x1={x(active! + 1)}
                x2={x(active! + 1)}
                y1={PAD.top}
                y2={y(0)}
              />
            )}
            <text x={PAD.left} y={HEIGHT - 6}>
              {label(points[0].at)}
            </text>
            {points.length > 1 && (
              <text x={width - PAD.right} y={HEIGHT - 6} textAnchor="end">
                {label(last.at)}
              </text>
            )}
          </svg>
        )}
        {point && (
          <div
            className="opens-tip"
            style={{
              left: Math.min(Math.max(x(active! + 1), 95), width - 95),
            }}
          >
            <strong>
              {point.total} of {sent} opened
            </strong>
            <span>
              {point.opened} that {unit} · {label(point.at)}
            </span>
            {during.map((m) => (
              <span key={m.id}>
                {reminderLabel(m)}: {plural(m.students, "student")}
              </span>
            ))}
          </div>
        )}
      </div>
      {timeline.later > 0 && (
        <p className="fine-print">
          {plural(timeline.later, "student")} opened it after this period.
        </p>
      )}
      <details>
        <summary>Opens as a table</summary>
        <div
          className="table-wrap"
          role="region"
          aria-label={`Opens by ${unit}`}
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th>{unit === "hour" ? "Hour" : "Day"}</th>
                <th>Opened then</th>
                <th>Opened by then</th>
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.at}>
                  <td>{label(p.at)}</td>
                  <td>{p.opened}</td>
                  <td>{p.total}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
