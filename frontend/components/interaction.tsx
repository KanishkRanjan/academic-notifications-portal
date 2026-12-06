import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

export function Dialog({
  heading,
  onDismiss,
  dismissOnBackdrop = false,
  children,
}: {
  heading: string;
  onDismiss?: () => void;
  dismissOnBackdrop?: boolean;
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
      className="modal panel"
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
  const [focused, setFocused] = useState<T | null>(null);
  const current = items.find((item) => item.id === selected) ?? items[0];
  if (!current) return null;

  return (
    <>
      <div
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

export function LoadError({
  message,
  retry,
}: {
  message: string;
  retry: () => void;
}) {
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
