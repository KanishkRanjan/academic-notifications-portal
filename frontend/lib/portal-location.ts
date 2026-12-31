"use client";

import { useSyncExternalStore, type MouseEvent } from "react";

const locationChanged = "portal-location-change";

// --- typed work that is not saved ---------------------------------------------------------------

/** What is typed but not saved, each with what forgets the copy of it, and where that page is. */
const unsaved = new Set<() => void>();
let editing = { href: "", state: null as unknown };

/** Has the page ask before it is left. Returns what ends that. Null ends it for everything. */
export function guard(forget: (() => void) | null) {
  if (!forget) {
    unsaved.clear();
    return () => {};
  }
  unsaved.add(forget);
  editing = { href: window.location.href, state: window.history.state };
  return () => void unsaved.delete(forget);
}

/** Whether nothing is typed that is not saved. */
export const nothingUnsaved = () => !unsaved.size;

/** Asks, when something is typed but not saved, and forgets nothing yet. */
export const agreesToLeave = () =>
  !unsaved.size ||
  window.confirm("Leave without saving? Your changes will be lost.");

/** The same right before leaving. Whoever leaves gives up what was typed. */
export function mayLeave() {
  if (!agreesToLeave()) return false;
  for (const forget of unsaved) forget();
  unsaved.clear();
  return true;
}

/** An editor notes its audience in the address, which does not leave it. */
function samePage(a: URL, b: URL) {
  const [one, two] = [a, b].map((url) => {
    const params = new URLSearchParams(url.search);
    params.delete("audience");
    return `${url.pathname}?${params}`;
  });
  return one === two;
}

if (typeof window !== "undefined") {
  window.addEventListener("beforeunload", (event) => {
    if (unsaved.size) event.preventDefault();
  });
  // The browser has gone back already, so staying means opening the editor's address again.
  window.addEventListener(
    "popstate",
    (event) => {
      if (!unsaved.size) return;
      // A link to a part of this page, such as "Skip to content", does not leave it.
      const here = new URL(window.location.href);
      if (samePage(new URL(editing.href), here) || mayLeave()) return;
      event.stopImmediatePropagation();
      // The list is now another number of steps away, so its link opens its address instead.
      const state = {
        ...(editing.state as object),
        portalBackSteps: undefined,
      };
      window.history.pushState(state, "", editing.href);
    },
    true,
  );
}

function subscribe(callback: () => void) {
  window.addEventListener(locationChanged, callback);
  window.addEventListener("popstate", callback);
  return () => {
    window.removeEventListener(locationChanged, callback);
    window.removeEventListener("popstate", callback);
  };
}

function currentLocation() {
  return window.location.pathname + window.location.search;
}

export function usePortalLocation() {
  const location = useSyncExternalStore(subscribe, currentLocation, () => "/");
  const separator = location.indexOf("?");
  return separator < 0
    ? { pathname: location, params: new URLSearchParams() }
    : {
        pathname: location.slice(0, separator),
        params: new URLSearchParams(location.slice(separator + 1)),
      };
}

/** Opens an address of the portal. Says whether it did: somebody may stay to save what they typed. */
export function updatePortalLocation(
  destination: string | URL,
  replace = false,
  backSteps?: number,
) {
  const current = new URL(window.location.href);
  const next = new URL(destination, current);
  if (current.href === next.href) return true;
  if (!samePage(current, next) && !mayLeave()) return false;
  const steps =
    backSteps ?? (replace ? window.history.state?.portalBackSteps : undefined);
  const state = steps ? { portalBackSteps: steps } : null;
  if (replace) window.history.replaceState(state, "", next);
  else window.history.pushState(state, "", next);
  window.dispatchEvent(new Event(locationChanged));
  return true;
}

export function updatePortalParams(
  values: Record<string, string | null>,
  replace = false,
  backSteps?: number,
) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(values)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  return updatePortalLocation(url, replace, backSteps);
}

/** Opens one item of a list, from its top. With `replace`, going back still leads to the list. */
export function openItem(href: string, replace = false) {
  if (!updatePortalLocation(href, replace, replace ? undefined : 1)) return;
  document.querySelector("main")?.focus();
  window.scrollTo(0, 0);
}

const stepsBack = () => {
  const steps = window.history.state?.portalBackSteps;
  return Number.isSafeInteger(steps) && steps > 0 ? (steps as number) : 0;
};

/** Whether this address was opened from a page of the portal that `returnToPortalList` returns to. */
export const openedFromList = () => stepsBack() > 0;

export function returnToPortalList(fallback: string | URL) {
  if (openedFromList()) {
    if (mayLeave()) window.history.go(-stepsBack());
  } else updatePortalLocation(fallback, true);
}

export function routeId(params: URLSearchParams, key: string) {
  const value = params.get(key);
  if (!value || !/^\d+$/.test(value)) return null;
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

export function usePortalTab<T extends string>(
  key: string,
  choices: readonly T[],
  fallback: T,
) {
  const { params } = usePortalLocation();
  const value = params.get(key);
  const selected = choices.find((choice) => choice === value) ?? fallback;
  function select(next: T, clear: string[] = []) {
    if (next === selected) return;
    updatePortalParams({
      ...Object.fromEntries(clear.map((name) => [name, null])),
      [key]: next,
    });
  }
  return [selected, select] as const;
}

/** Opens in the page on a plain click, and in a new tab when the reader asks for one. */
export function plainClick(event: MouseEvent, open: () => void) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  open();
}
