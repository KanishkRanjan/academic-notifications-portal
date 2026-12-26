import { useEffect, useState } from "react";
import { z } from "zod";
import { api } from "../lib/api";
import { errorMessage, type AcademicData } from "../lib/academic";
import { dateLabel } from "../lib/documents";
import { plural } from "../lib/reports";
import { reread } from "../lib/reread";
import { FormDialog } from "./interaction";

type Period = AcademicData["periods"][number];
type Holiday = AcademicData["holidays"][number];
type Changed = () => Promise<void>;

const savedSchema = z.object({ id: z.number() });
const classesSchema = z.object({ classes: z.number().nullable() });

/** "Fri 25 Dec 2026" */
const date = (value: string) =>
  dateLabel(value, {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).replaceAll(",", "");
/** "1 Jul 2026" */
const dayOfYear = (value: string) =>
  dateLabel(value, { day: "numeric", month: "short", year: "numeric" });
const dates = ({ starts, ends }: Holiday) =>
  starts === ends ? date(starts) : `${date(starts)} – ${date(ends)}`;

type Dates = { name: string; starts: string; ends: string };
const NOTHING: Dates = { name: "", starts: "", ends: "" };

/** A name with a first and a last day, for a year or a holiday. */
function DateFields({
  value,
  onChange,
}: {
  value: Dates;
  onChange: (value: Dates) => void;
}) {
  return (
    <>
      <label className="field">
        Name
        <input
          required
          data-initial-focus={value === NOTHING ? "" : undefined}
          maxLength={80}
          value={value.name}
          onChange={(event) => onChange({ ...value, name: event.target.value })}
        />
      </label>
      <div className="two-fields">
        <label className="field">
          First day
          <input
            type="date"
            required
            value={value.starts}
            onChange={(event) => {
              const starts = event.target.value;
              // Most holidays last one day, so the last day follows until it has its own date.
              const ends =
                !value.ends || value.ends === value.starts
                  ? starts
                  : value.ends;
              onChange({ ...value, starts, ends });
            }}
          />
        </label>
        <label className="field">
          Last day
          <input
            type="date"
            required
            min={value.starts}
            value={value.ends}
            onChange={(event) =>
              onChange({ ...value, ends: event.target.value })
            }
          />
        </label>
      </div>
    </>
  );
}

const fields = ({ name, starts, ends }: Dates) => ({
  name: name.trim(),
  starts,
  ends,
});

function ChangeYear({
  period,
  changed,
  close,
}: {
  period: Period;
  changed: Changed;
  close: () => void;
}) {
  const [value, setValue] = useState<Dates>(period);
  return (
    <FormDialog
      title="Change academic year"
      confirm="Save changes"
      close={close}
      save={async () => {
        await api("academic/period-change", savedSchema, {
          ...fields(value),
          period: period.id,
        });
        await reread(changed);
      }}
    >
      <DateFields value={value} onChange={setValue} />
    </FormDialog>
  );
}

function AddYear({ changed }: { changed: Changed }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <section className="section-spaced" aria-labelledby="add-year-heading">
      <h2 id="add-year-heading">Add an academic year</h2>
      <form
        className="period-form"
        onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          setBusy(true);
          setMessage("");
          try {
            await api(
              "academic/periods",
              savedSchema,
              Object.fromEntries(new FormData(form)),
            );
            form.reset();
            await reread(changed);
            setMessage("Academic year added.");
          } catch (error) {
            setMessage(errorMessage(error));
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="field">
          Name
          <input
            name="name"
            required
            maxLength={80}
            placeholder="e.g. 2027–28"
          />
        </label>
        <label className="field">
          Starts on
          <input type="date" name="starts" required />
        </label>
        <label className="field">
          Ends on
          <input type="date" name="ends" required />
        </label>
        <button className="button primary" disabled={busy}>
          Add year
        </button>
      </form>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
    </section>
  );
}

function HolidayWindow({
  holiday,
  mayTell,
  placed,
  today,
  changed,
  close,
}: {
  holiday?: Holiday;
  /** Whether an academic year covers today, so that students are in a batch. */
  placed: boolean;
  mayTell: boolean;
  today: string;
  changed: Changed;
  close: () => void;
}) {
  const [value, setValue] = useState<Dates>(holiday ?? NOTHING);
  const [tell, setTell] = useState(false);
  const [classes, setClasses] = useState<number | null>(null);
  const { starts, ends } = value;
  useEffect(() => {
    setClasses(null);
    if (!starts || !ends || ends < starts) return;
    let active = true;
    // Without the count the holiday can still be saved.
    api(
      `academic/holiday-classes?starts=${starts}&ends=${ends}`,
      classesSchema,
    ).then(
      (found) => active && setClasses(found.classes),
      () => {},
    );
    return () => {
      active = false;
    };
  }, [starts, ends]);
  // The announcement follows every change, so whoever cannot publish it cannot change the holiday.
  const locked = !!holiday?.told && !mayTell;
  const over = !!ends && ends < today;
  const hidden = starts === holiday?.starts && ends === holiday.ends;
  return (
    <FormDialog
      title={holiday ? "Edit holiday" : "Add holiday"}
      confirm={holiday ? "Save changes" : "Add holiday"}
      ready={!locked}
      remove={
        holiday && !locked
          ? {
              label: "Remove",
              run: async () => {
                await api("academic/holiday-remove", savedSchema, {
                  holiday: holiday.id,
                });
                await reread(changed);
              },
            }
          : undefined
      }
      close={close}
      save={async () => {
        await api("academic/holidays", savedSchema, {
          ...fields(value),
          ...(holiday ? { holiday: holiday.id } : { tell: tell && !over }),
        });
        await reread(changed);
      }}
    >
      <DateFields value={value} onChange={setValue} />
      {classes !== null && (
        <p className="muted" role="status">
          {classes
            ? `${plural(classes, "class", "classes")} on ${starts === ends ? "this day" : "these days"} ${
                hidden
                  ? classes === 1
                    ? "does not show"
                    : "do not show"
                  : "will not show"
              }. ${classes === 1 ? "It comes" : "They come"} back if you remove the holiday.`
            : `No classes are planned on ${starts === ends ? "this day" : "these days"}.`}
        </p>
      )}
      {holiday?.told && (
        <p className="muted">
          {locked
            ? "Students were told about this holiday. Only staff who may publish an announcement for the whole college can change or remove it."
            : over
              ? holiday.ends < today
                ? "Students were told about this holiday. If you remove it, its announcement is taken down."
                : "Students were told about this holiday. These days are over, so its announcement is taken down."
              : "Students were told about this holiday. If you change it, they get a corrected announcement. If you remove it, its announcement is taken down and they get no message."}
        </p>
      )}
      {!holiday && mayTell && !over && (
        <label className="choice">
          <input
            type="checkbox"
            checked={tell}
            onChange={(event) => setTell(event.target.checked)}
          />
          Tell students with an announcement
        </label>
      )}
      {tell && !holiday && !over && !placed && (
        <p className="muted" role="status">
          No academic year covers today, so everyone can read the announcement
          but no student gets it in the inbox.
        </p>
      )}
    </FormDialog>
  );
}

/** The college's years and its holidays. */
export function CollegeCalendar({
  data,
  changed,
}: {
  data: AcademicData;
  changed: Changed;
}) {
  const [shown, setShown] = useState<
    { year: Period } | { holiday?: Holiday } | null
  >(null);
  const close = () => setShown(null);
  return (
    <>
      <div
        className="table-wrap"
        role="region"
        aria-label="College calendar"
        tabIndex={0}
      >
        <h2>College calendar</h2>
        <p className="muted small">
          The first and last day of each academic year.
        </p>
        <table className="stacked-table year-table">
          <thead>
            <tr>
              <th>Academic year</th>
              <th>Starts</th>
              <th>Ends</th>
              <th>Status</th>
              <th>
                <span className="visually-hidden">Change</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.periods.map((period) => (
              <tr key={period.id}>
                <td>
                  <strong>{period.name}</strong>
                </td>
                <td data-label="Starts">{dayOfYear(period.starts)}</td>
                <td data-label="Ends">{dayOfYear(period.ends)}</td>
                <td data-label="Status">
                  {period.id === data.current_period_id
                    ? "Current"
                    : period.starts > data.calendar_date
                      ? "Upcoming"
                      : "Past"}
                </td>
                <td>
                  <button
                    type="button"
                    className="text-button"
                    aria-label={`Change dates of ${period.name}`}
                    onClick={() => setShown({ year: period })}
                  >
                    Change dates
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!data.current_period_id && (
          <p className="notice">No academic year covers today.</p>
        )}
      </div>
      <section className="section-spaced" aria-labelledby="holidays-heading">
        <div className="holidays-heading">
          <h2 id="holidays-heading">Holidays</h2>
          <button
            type="button"
            className="button primary"
            onClick={() => setShown({ holiday: undefined })}
          >
            Add holiday
          </button>
        </div>
        <p className="muted small">
          No classes show on these days, for the whole college. Exams still do.
        </p>
        {data.holidays.length > 0 && (
          <ul className="holiday-rows">
            {data.holidays.map((holiday) => (
              <li key={holiday.id}>
                <strong>{holiday.name}</strong>
                <span>{dates(holiday)}</span>
                <button
                  type="button"
                  className="text-button"
                  aria-label={`Edit ${holiday.name}`}
                  onClick={() => setShown({ holiday })}
                >
                  Edit
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <AddYear changed={changed} />
      {shown &&
        (!("year" in shown) ? (
          <HolidayWindow
            holiday={shown.holiday}
            mayTell={data.can_announce}
            placed={data.periods.some(
              ({ starts, ends }) =>
                starts <= data.calendar_date && data.calendar_date <= ends,
            )}
            today={data.calendar_date}
            changed={changed}
            close={close}
          />
        ) : (
          <ChangeYear period={shown.year} changed={changed} close={close} />
        ))}
    </>
  );
}
