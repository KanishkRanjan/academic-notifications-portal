/** Notifications on this device, a phone or a computer: turning them on and off, and opening the post one is about. */
import { api, loadSession, okSchema } from "./api";
import { z } from "zod";

/** `none`: this browser cannot show them. `blocked`: the person said no, which only the device’s settings can undo. */
export type PhoneState = "none" | "off" | "on" | "blocked";

const registration = async () =>
  "serviceWorker" in navigator &&
  "PushManager" in window &&
  "Notification" in window
    ? ((await navigator.serviceWorker.getRegistration()) ?? null)
    : null;
const subscription = async () =>
  (await registration())?.pushManager.getSubscription() ?? null;

/** Where this device gets its notifications, or empty when they are off. */
export const phoneAddress = async () =>
  (await subscription().catch(() => null))?.endpoint ?? "";

const base64 = (bytes: ArrayBuffer | null) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes ?? new ArrayBuffer(0))))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");

/**
 * What this device does now. A subscription of somebody else, or for an older key of the portal,
 * ends here: this device must not show another person's notifications.
 */
export async function phoneState(key: string): Promise<PhoneState> {
  if (!key || !(await registration())) return "none";
  if (Notification.permission === "denied") return "blocked";
  const current = await subscription();
  if (!current) return "off";
  const { on } = await api("phones/check", z.object({ on: z.boolean() }), {
    endpoint: current.endpoint,
  });
  if (on && base64(current.options.applicationServerKey) === key) return "on";
  await turnOff();
  return "off";
}

/** Has to be called by a press, because only then does the browser ask its own question. */
export async function turnOn(key: string): Promise<PhoneState> {
  const answer = await Notification.requestPermission();
  if (answer === "denied") return "blocked";
  const worker = await registration();
  if (answer !== "granted" || !worker) return "off";
  const created = await worker.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  });
  try {
    await api("phones", okSchema, {
      endpoint: created.endpoint,
      p256dh: base64(created.getKey("p256dh")),
      auth: base64(created.getKey("auth")),
    });
  } catch (error) {
    await created.unsubscribe();
    throw error;
  }
  return "on";
}

export async function turnOff() {
  const current = await subscription();
  if (!current) return;
  // Without its subscription the device stays silent, even when the portal does not hear about it.
  await current.unsubscribe();
  await api("phones/remove", okSchema, { endpoint: current.endpoint });
}

export async function signOut() {
  // Another tab may have signed in since, and then this page's own key no longer counts.
  await loadSession();
  await turnOff().catch(() => {});
  await api("logout", okSchema, {});
}

/** Runs when a notification is pressed while the portal is open. */
export function onNotification(open: (address: string) => void) {
  if (!("serviceWorker" in navigator)) return;
  const listener = ({ data }: MessageEvent) => {
    if (
      typeof data?.open === "string" &&
      /^\/(\?post=\d+|inbox|meetings\?meeting=\d+)$/.test(data.open)
    )
      open(data.open);
  };
  navigator.serviceWorker.addEventListener("message", listener);
  return () => navigator.serviceWorker.removeEventListener("message", listener);
}
