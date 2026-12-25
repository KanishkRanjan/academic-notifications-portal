import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { UNREACHABLE } from "../lib/api";
import { usePortalLocation } from "../lib/portal-location";
import { NotHere } from "./connection";

export function Dialog({
  heading,
  onDismiss,
  dismissOnBackdrop = false,
  sheet = false,
  children,
}: {
  heading: string;
  onDismiss?: () => void;
  dismissOnBackdrop?: boolean;
  /** On a phone it comes up from the bottom. */
  sheet?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    dialog.querySelector<HTMLElement>("[data-initial-focus]")?.focus();
    return () => dialog.close();
  }, []);

  return (
    <dialog
      ref={ref}
      className={`modal panel${sheet ? " sheet" : ""}`}
      aria-labelledby={heading}
      onCancel={(event) => {
        event.preventDefault();
        onDismiss?.();
      }}
      onClick={(event) => {
        if (!dismissOnBackdrop || event.target !== event.currentTarget) return;
        const { left, right, top, bottom } =
          event.currentTarget.getBoundingClientRect();
        if (
          event.clientX < left ||
          event.clientX > right ||
          event.clientY < top ||
          event.clientY > bottom
        )
          onDismiss?.();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Tab") return;
        const stops = Array.from(
          event.currentTarget.querySelectorAll<HTMLElement>(
            "a[href], button, input, select, textarea",
          ),
        ).filter(
          (element) =>
            !element.matches(":disabled") &&
            element.getClientRects().length > 0,
        );
        const first = stops[0];
        const last = stops.at(-1);
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }}
    >
      {children}
    </dialog>
  );
}

/** A window with a few fields. It stays open, with what went wrong, until it is saved. */
export function FormDialog({
  title,
  confirm,
  back = "Go back",
  danger = false,
  ready = true,
  remove,
  save,
  close,
  children,
}: {
  title: string;
  confirm: string;
  back?: string;
  /** What it does cannot be undone, so its button is red. */
  danger?: boolean;
  ready?: boolean;
  /** A red link at the left for getting rid of the thing itself. */
  remove?: { label: string; run: () => Promise<unknown> | void };
  save: () => Promise<unknown>;
  close: () => void;
  children?: ReactNode;
}) {
  const heading = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work: () => Promise<unknown> | void) => {
    setBusy(true);
    setError("");
    try {
      await work();
      close();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The request failed.");
      setBusy(false);
    }
  };
  return (
    <Dialog heading={heading} onDismiss={busy ? undefined : close}>
      <h2 id={heading}>{title}</h2>
      <form
        className="form-window"
        onSubmit={(event) => {
          event.preventDefault();
          void run(save);
        }}
      >
        {children}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          {remove && (
            <button
              type="button"
              className="text-button dialog-remove"
              disabled={busy}
              onClick={() => void run(remove.run)}
            >
              {remove.label}
            </button>
          )}
          <button
            type="button"
            className="button"
            data-initial-focus={danger ? "" : undefined}
            disabled={busy}
            onClick={close}
          >
            {back}
          </button>
          <button
            className={`button primary${danger ? " danger-button" : ""}`}
            disabled={busy || !ready}
          >
            {confirm}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Says that an editor shows what was typed before the page was left. */
export function RestoredNote({
  startAgain,
  children,
}: {
  startAgain: () => void;
  /** What could not be kept. */
  children?: ReactNode;
}) {
  return (
    <p className="notice" role="status">
      What you typed before is back. It is not saved yet. {children}{" "}
      <button type="button" className="text-button" onClick={startAgain}>
        Start again without it
      </button>
    </p>
  );
}

/** The time, moving on while the page stays open, so “Now” and “Next” stay right. */
export function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

export function SectionTabs<T extends string>({
  label,
  items,
  selected,
  onSelect,
  children,
}: {
  label: string;
  items: { id: T; label: string }[];
  selected: T;
  onSelect: (id: T) => void;
  children: ReactNode;
}) {
  const prefix = useId();
  const strip = useRef<HTMLDivElement>(null);
  const [focused, setFocused] = useState<T | null>(null);
  const current = items.find((item) => item.id === selected) ?? items[0];
  const names = items.map((item) => item.label).join();
  // In a strip too narrow for every tab, the chosen one sits in the middle, also after the
  // page is turned or the font arrives. Its edges fade where more tabs follow.
  useLayoutEffect(() => {
    const box = strip.current;
    if (!box) return;
    let width = 0;
    const mark = () => {
      const left = box.scrollLeft > 1;
      const right = box.scrollLeft + box.clientWidth < box.scrollWidth - 1;
      if (left || right)
        box.dataset.more = left && right ? "both" : left ? "left" : "right";
      else delete box.dataset.more;
    };
    const centre = () => {
      width = box.clientWidth;
      const tab = box.querySelector<HTMLElement>('[aria-selected="true"]');
      if (tab)
        box.scrollLeft =
          tab.offsetLeft - box.offsetLeft - (width - tab.offsetWidth) / 2;
      mark();
    };
    centre();
    const watch = new ResizeObserver(() => {
      if (box.clientWidth !== width) centre();
    });
    watch.observe(box);
    box.addEventListener("scroll", mark, { passive: true });
    let open = true;
    void document.fonts.ready.then(() => open && centre());
    return () => {
      open = false;
      watch.disconnect();
      box.removeEventListener("scroll", mark);
    };
  }, [current?.id, names]);
  if (!current) return null;

  return (
    <>
      <div
        ref={strip}
        className="admin-tabs"
        role="tablist"
        aria-label={label}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget))
            setFocused(null);
        }}
      >
        {items.map((item, index) => (
          <button
            type="button"
            role="tab"
            id={`${prefix}-tab-${item.id}`}
            aria-controls={`${prefix}-panel-${item.id}`}
            aria-selected={item.id === current.id}
            tabIndex={item.id === (focused ?? current.id) ? 0 : -1}
            onFocus={() => setFocused(item.id)}
            className={item.id === current.id ? "selected" : ""}
            key={item.id}
            onClick={() => onSelect(item.id)}
            onKeyDown={(event) => {
              let target;
              switch (event.key) {
                case "ArrowLeft":
                  target = items[(index + items.length - 1) % items.length];
                  break;
                case "ArrowRight":
                  target = items[(index + 1) % items.length];
                  break;
                case "Home":
                  target = items[0];
                  break;
                case "End":
                  target = items.at(-1);
                  break;
                default:
                  return;
              }
              event.preventDefault();
              if (target)
                document.getElementById(`${prefix}-tab-${target.id}`)?.focus();
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
      {items.map(({ id }) => (
        <div
          key={id}
          id={`${prefix}-panel-${id}`}
          role="tabpanel"
          aria-labelledby={`${prefix}-tab-${id}`}
          hidden={id !== current.id}
          tabIndex={0}
        >
          {id === current.id && children}
        </div>
      ))}
    </>
  );
}

/** A page's name, one line of help, and what can be done from the top of it. */
export function PageHeading({
  title,
  id,
  help,
  actions,
}: {
  title: ReactNode;
  id?: string;
  help?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        <h1 id={id}>{title}</h1>
        {help && <p>{help}</p>}
      </div>
      {actions && <div className="page-heading-actions">{actions}</div>}
    </div>
  );
}

/**
 * The browser's file input with a readable face. Put it inside the field's label, or
 * name it with aria-labelledby. `chosen` replaces the file names when the page keeps
 * the file itself; `button` shows only the button, for a file that is sent at once.
 */
export function FileField({
  chosen,
  button,
  onChange,
  ...input
}: Omit<ComponentProps<"input">, "type" | "className"> & {
  chosen?: string;
  button?: string;
}) {
  const [names, setNames] = useState("");
  const shown = chosen ?? names;
  const what = input.multiple ? "files" : "file";
  return (
    <span
      className={`file-field${shown ? " chosen" : ""}${button ? " button-only" : ""}`}
    >
      <input
        {...input}
        type="file"
        onChange={(event) => {
          setNames(
            Array.from(event.currentTarget.files ?? [], (f) => f.name).join(
              ", ",
            ),
          );
          onChange?.(event);
        }}
      />
      <span className="button" aria-hidden="true">
        {button ?? (shown ? `Change ${what}` : `Choose ${what}`)}
      </span>
      {!button && (
        <span className="file-field-name" aria-hidden="true">
          {shown || `No ${what} chosen`}
        </span>
      )}
    </span>
  );
}

export function LoadError({
  message,
  retry,
}: {
  message: string;
  retry: () => void;
}) {
  const latest = useRef(retry);
  useEffect(() => {
    latest.current = retry;
  });
  const again = useCallback(() => latest.current(), []);
  if (message === UNREACHABLE) return <NotHere retry={again} />;
  return (
    <div className="load-error">
      <p role="alert" className="error">
        {message}
      </p>
      <button type="button" className="button" onClick={retry}>
        Try again
      </button>
    </div>
  );
}

const PAGE = 50;
/** How far each long list was opened, so that it is as long as before after going back to it. */
const opened = new Map<string, number>();

/**
 * Shows a long list a page at a time, because drawing thousands of rows makes the page slow.
 * It starts again when the address or `reset` changes. The first `least` rows are always there.
 */
export function usePage<T>(rows: T[], reset = "", least = 0) {
  const { pathname, params } = usePortalLocation();
  const [, setChanges] = useState(0);
  const key = `${pathname}?${params} ${reset}`;
  const count = Math.max(PAGE, least, opened.get(key) ?? 0);
  return {
    rows: rows.slice(0, count),
    more: rows.length > count && (
      <button
        type="button"
        className="button report-more"
        onClick={() => {
          opened.set(key, count + PAGE);
          setChanges((changes) => changes + 1);
        }}
      >
        Show {Math.min(PAGE, rows.length - count)} more of{" "}
        {rows.length.toLocaleString("en-IN")}
      </button>
    ),
  };
}
