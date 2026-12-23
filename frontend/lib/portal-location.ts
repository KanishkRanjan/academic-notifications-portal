"use client";

import { useSyncExternalStore, type MouseEvent } from "react";

const locationChanged = "portal-location-change";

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

export function updatePortalLocation(
  destination: string | URL,
  replace = false,
  backSteps?: number,
) {
  const current = new URL(window.location.href);
  const next = new URL(destination, current);
  if (current.href === next.href) return;
  const steps =
    backSteps ?? (replace ? window.history.state?.portalBackSteps : undefined);
  const state = steps ? { portalBackSteps: steps } : null;
  if (replace) window.history.replaceState(state, "", next);
  else window.history.pushState(state, "", next);
  window.dispatchEvent(new Event(locationChanged));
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
  updatePortalLocation(url, replace, backSteps);
}

/** Opens one item of a list, from its top. With `replace`, going back still leads to the list. */
export function openItem(href: string, replace = false) {
  updatePortalLocation(href, replace, replace ? undefined : 1);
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
  if (openedFromList()) window.history.go(-stepsBack());
  else updatePortalLocation(fallback, true);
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
