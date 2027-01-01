import {
  useEffect,
  useId,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  Check,
  Download,
  EllipsisVertical,
  Share,
  SquarePlus,
  X,
} from "lucide-react";
import { followNewest } from "../lib/newest";
import { Drawing } from "./drawing";
import { Dialog } from "./interaction";

/** Chrome's own question, which it hands over until the person presses Install. */
type Question = Event & { prompt: () => Promise<unknown> };
/** How this device installs the portal, or null when it is installed or the browser cannot do it. */
type Way = "ask" | "iphone" | "android" | "mac" | null;

let question: Question | null = null;
// Chrome and the app it installed share this storage, so the browser knows about the app too.
const INSTALLED = "campus-installed";
let installed = false;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());

function remember(now: boolean) {
  installed = now;
  try {
    if (now) localStorage.setItem(INSTALLED, "yes");
    else localStorage.removeItem(INSTALLED);
  } catch {
    // Without storage the browser only offers to install once more.
  }
}

const asApp = () =>
  window.matchMedia("(display-mode: standalone)").matches ||
  ("standalone" in navigator && !!navigator.standalone);

if (typeof window !== "undefined") {
  try {
    installed = localStorage.getItem(INSTALLED) === "yes";
  } catch {
    // As above.
  }
  if (asApp()) remember(true);
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    question = event as Question;
    // Chrome asks only where the app is missing, also after somebody removed it.
    remember(false);
    changed();
  });
  window.addEventListener("appinstalled", () => {
    remember(true);
    changed();
  });
}

// An iPad says that it is a Mac, but no Mac has a touch screen.
const isApple = () =>
  /iPhone|iPad/.test(navigator.userAgent) ||
  (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
// Safari installs websites on a Mac since version 17. Other browsers there do not name a version so.
const isMacSafari = () =>
  Number(
    /Macintosh.* Version\/(\d+).* Safari/.exec(navigator.userAgent)?.[1],
  ) >= 17;

function way(): Way {
  if (installed || asApp()) return null;
  if (isApple()) return "iphone";
  if (question) return "ask";
  if (/Android/.test(navigator.userAgent)) return "android";
  return isMacSafari() ? "mac" : null;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Opens the pages without a connection, and moves to a newer version. Not while developing, where files change all the time. */
export function useOfflinePages() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    if (process.env.NODE_ENV === "production") {
      void navigator.serviceWorker
        .register("/sw.js", { updateViaCache: "none" })
        .catch(() => {});
      return followNewest();
    }
    void navigator.serviceWorker
      .getRegistrations()
      .then((all) => all.forEach((one) => void one.unregister()));
  }, []);
}

/** Puts the number of unread posts on the app's icon, where the device can show it. */
export function useIconCount(count: number) {
  useEffect(() => {
    if (!("setAppBadge" in navigator)) return;
    void (
      count ? navigator.setAppBadge(count) : navigator.clearAppBadge()
    ).catch(() => {});
  }, [count]);
}

function useInstall() {
  const how = useSyncExternalStore(subscribe, way, () => null);
  const [steps, setSteps] = useState(false);
  return {
    how,
    start: () => {
      if (how !== "ask") return setSteps(true);
      void question?.prompt();
      // Chrome asks once with each question. It sends another if the person says no.
      question = null;
      changed();
    },
    dialog: steps && how && how !== "ask" && (
      <Steps how={how} close={() => setSteps(false)} />
    ),
  };
}

type Step = [typeof Share, ReactNode];
const STEPS: Record<Exclude<Way, "ask" | null>, Step[]> = {
  iphone: [
    [
      Share,
      <>
        Press <strong>Share</strong> in your browser. It may be behind the
        button with three dots.
      </>,
    ],
    [
      SquarePlus,
      <>
        Choose <strong>Add to Home Screen</strong>
      </>,
    ],
    [
      Check,
      <>
        Press <strong>Add</strong>, then open Campus from your Home Screen and
        sign in
      </>,
    ],
  ],
  android: [
    [
      EllipsisVertical,
      <>
        Open the <strong>menu</strong> of your browser
      </>,
    ],
    [
      SquarePlus,
      <>
        Choose <strong>Install app</strong> or{" "}
        <strong>Add to Home screen</strong>
      </>,
    ],
    [Check, <>Open Campus from your Home screen</>],
  ],
  mac: [
    [
      Share,
      <>
        Press <strong>Share</strong> in Safari’s toolbar
      </>,
    ],
    [
      SquarePlus,
      <>
        Choose <strong>Add to Dock</strong>
      </>,
    ],
    [
      Check,
      <>
        Press <strong>Add</strong>, then open Campus from your Dock and sign in
      </>,
    ],
  ],
};

function Steps({ how, close }: { how: keyof typeof STEPS; close: () => void }) {
  const heading = useId();
  return (
    <Dialog heading={heading} onDismiss={close} dismissOnBackdrop sheet>
      <button
        type="button"
        className="icon-button modal-close"
        aria-label="Close"
        onClick={close}
      >
        <X size={20} />
      </button>
      <h2 id={heading}>Install Campus</h2>
      <ol className="install-steps">
        {STEPS[how].map(([Icon, text], index) => (
          <li key={index}>
            <Icon size={24} aria-hidden="true" />
            <span>{text}</span>
          </li>
        ))}
      </ol>
    </Dialog>
  );
}

/** In Preferences, on a phone or computer that can install the app and does not have it yet. */
export function InstallBand() {
  const { how, start, dialog } = useInstall();
  if (!how) return null;
  return (
    <section className="install-band" aria-labelledby="install-heading">
      <div>
        <h2 id="install-heading">Install Campus</h2>
        <p>Opens like an app, also without internet.</p>
        <button type="button" className="button primary" onClick={start}>
          {how === "ask" ? "Install" : "Show me how"}
        </button>
      </div>
      <Drawing viewBox="28 8 184 108">
        <path d="m48 78 34-54 50-4 58 50-56 40z" fill="#94c4ff" stroke="none" />
        <rect x="62" y="24" width="104" height="70" rx="7" fill="white" />
        <path d="M50 94h128l-6 12H56z" fill="white" />
        <path d="M104 100h20" strokeWidth="3" />
        <rect x="75" y="37" width="18" height="18" rx="4" fill="#ffc895" />
        <rect x="101" y="37" width="18" height="18" rx="4" fill="#e5d2ff" />
        <rect x="75" y="63" width="18" height="18" rx="4" fill="#bee29c" />
        <rect x="101" y="63" width="18" height="18" rx="4" fill="#0673f9" />
        <circle cx="162" cy="84" r="17" fill="#1781eb" />
        <path d="M162 75v17m-7-6 7 7 7-7" stroke="white" strokeWidth="3" />
        <path d="M44 48h11m-5-5v10m134-12h11m-5-5v10" />
      </Drawing>
      {dialog}
    </section>
  );
}

/** The same in the menu. */
export function InstallItem() {
  const { how, start, dialog } = useInstall();
  if (!how) return null;
  return (
    <>
      <button type="button" className="nav-item" onClick={start}>
        <Download size={19} aria-hidden="true" />
        Install Campus
      </button>
      {dialog}
    </>
  );
}
