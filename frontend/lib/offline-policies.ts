import { z } from "zod";

type PolicyRequest =
  | { type: "read" | "refresh" | "save-library" }
  | { type: "save-policy"; id: number };

const workerReply = z.discriminatedUnion("ok", [
  z.object({
    ok: z.literal(true),
    snapshot: z
      .object({
        library: z.boolean(),
        policies: z.array(z.object({ id: z.number() })),
      })
      .nullable(),
  }),
  z.object({ ok: z.literal(false) }),
]);

export function supportsOfflinePolicies() {
  return (
    typeof window !== "undefined" &&
    window.isSecureContext &&
    "serviceWorker" in navigator &&
    "caches" in window
  );
}

export async function registerOfflinePolicies() {
  if (!supportsOfflinePolicies()) return;
  await navigator.serviceWorker.register("/sw.js", {
    updateViaCache: "none",
  });
}

export async function offlinePolicies(message: PolicyRequest) {
  if (!supportsOfflinePolicies())
    throw new Error("Offline storage is unavailable.");
  const channel = new MessageChannel();
  try {
    const reply = await new Promise<z.infer<typeof workerReply> | null>(
      (resolve) => {
        const finish = (value: z.infer<typeof workerReply> | null) => {
          window.clearTimeout(timer);
          resolve(value);
        };
        const timer = window.setTimeout(() => finish(null), 12_000);
        channel.port1.onmessage = ({ data }) => {
          const reply = workerReply.safeParse(data);
          finish(reply.success ? reply.data : null);
        };
        void navigator.serviceWorker.ready
          .then(({ active }) => {
            if (active) active.postMessage(message, [channel.port2]);
            else finish(null);
          })
          .catch(() => finish(null));
      },
    );
    if (!reply?.ok) throw new Error("Could not update saved policies.");
    return reply.snapshot;
  } finally {
    channel.port1.close();
  }
}
