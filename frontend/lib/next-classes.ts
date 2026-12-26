export const NO_BATCH =
  "You are not in a batch at the moment, so you have no classes.";

/** The student's next classes, as Django read them on one day at the college. */
type NextClasses = {
  /** That day. A phone without a connection shows it for days. */
  today: string;
  date: string | null;
  covered: boolean;
  /** Whether the student was in a batch. */
  placed: boolean;
  holiday: string | null;
};

/** The holiday of `today`, if it is one, and what to say when no class is left to show. */
export function classNews(classes: NextClasses, today: string) {
  const fresh = classes.today === today;
  return {
    holiday: fresh ? classes.holiday : null,
    nothing: !classes.placed
      ? NO_BATCH
      : !fresh
        ? "Reconnect to see your next class."
        : classes.date
          ? "No more classes today."
          : classes.covered
            ? "You have no classes in the next two weeks."
            : "No timetable has been published for your batch yet.",
  };
}
