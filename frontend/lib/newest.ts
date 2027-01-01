/**
 * Moves a portal that is open to the newest version. A phone keeps an installed app open for days and
 * only shows it again, so without this it would stay on the version it was opened with.
 *
 * It opens the page again by itself when somebody comes back to the portal, or else with the next page
 * they open. Never while something is typed or a window is open, and once for each version.
 */
import { nothingUnsaved } from "./portal-location";
import { isOffline, onReturn } from "./saved";

const FILES = /\/_next\/static\/[\w./~%@-]+\.(?:js|css)/g;
const TRIED = "campus-version";
const PAUSE = 60_000;
const files = (text: string) => new Set(text.match(FILES) ?? []);

let newest = "";
let asked = 0;
/** Whether something was typed on this page, or anything was done since the portal is on the screen. */
let typed = false;
let used = false;

/** Asks the worker for the newest page, which it then has on this device, and names the page's files. */
async function ask() {
  const { active } = await navigator.serviceWorker.ready;
  return new Promise<string[]>((resolve) => {
    const { port1, port2 } = new MessageChannel();
    port1.onmessage = ({ data }) => {
      port1.close();
      resolve(data as string[]);
    };
    active?.postMessage({ newest: true }, [port2]);
  });
}

async function look() {
  if (newest || isOffline() || Date.now() - asked < PAUSE) return;
  asked = Date.now();
  // The page that is open has the names of its own files in it.
  const own = files(document.documentElement.innerHTML);
  const found = await ask();
  if (found.every((name) => own.has(name))) return;
  newest = found.join(" ");
  if (!used) move();
}

function move() {
  if (
    !newest ||
    typed ||
    !nothingUnsaved() ||
    isOffline() ||
    document.visibilityState !== "visible" ||
    document.querySelector("dialog[open]")
  )
    return;
  try {
    if (sessionStorage.getItem(TRIED) === newest) return;
    sessionStorage.setItem(TRIED, newest);
  } catch {
    // Nothing would stop this from happening again and again.
    return;
  }
  window.location.reload();
}

/** Starts looking for newer versions. Returns what ends that. */
export function followNewest() {
  const place = () =>
    window.location.pathname +
    (new URLSearchParams(window.location.search).get("post") ?? "");
  let page = place();
  const stop = new AbortController();
  const { signal } = stop;
  const on = (target: EventTarget, name: string, run: () => void) =>
    target.addEventListener(name, run, { signal, capture: true });
  on(document, "input", () => (typed = used = true));
  on(document, "pointerdown", () => (used = true));
  on(document, "keydown", () => (used = true));
  on(document, "visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    used = false;
    move();
    // The worker that keeps the pages may have a newer version too.
    void navigator.serviceWorker.ready
      .then((worker) => worker.update())
      .catch(() => {});
    void look();
  });
  const moved = () => {
    if (place() === page) return;
    page = place();
    typed = false;
    // After everything else that follows a new address.
    window.setTimeout(move);
    void look();
  };
  on(window, "portal-location-change", moved);
  on(window, "popstate", moved);
  // A phone is often shown again a moment before it has its connection back.
  signal.addEventListener(
    "abort",
    onReturn(() => {
      asked = 0;
      void look();
    }),
  );
  // A link from an email has a key in its address, which a page that opens again would not have.
  if (window.location.hash) used = true;
  void look();
  return () => stop.abort();
}
