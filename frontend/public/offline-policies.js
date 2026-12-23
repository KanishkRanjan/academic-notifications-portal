const banner = document.querySelector("#connection");
const heading = document.querySelector("h1");
const content = document.querySelector("#content");
const libraryLink = document.querySelector("#library-link");
const portalLink = document.querySelector("#portal-link");
const params = new URLSearchParams(location.search);
const policyId = Number(params.get("post"));
const revision = params.get("revision");
const day = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
// The year is shown only when it is not this one, as in the portal.
const dateTime = (at) =>
  at.toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    ...(at.getFullYear() !== new Date().getFullYear() && { year: "numeric" }),
    hour: "2-digit",
    minute: "2-digit",
  });
const warningAge = 7 * 24 * 60 * 60 * 1000;
let snapshot = null;
let checking = false;

if (policyId) {
  libraryLink.hidden = false;
  portalLink.href = "/?post=" + policyId;
  portalLink.textContent = "Open policy in portal";
}

function append(parent, tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function render(confirmedOnline) {
  const checked = snapshot ? new Date(snapshot.checkedAt) : null;
  const stale = checked && Date.now() - checked.getTime() >= warningAge;
  const connection = confirmedOnline
    ? "Saved policies are up to date."
    : "Offline copy. The portal could not be reached.";
  banner.textContent = [
    connection,
    checked && "Last checked " + dateTime(checked) + ".",
    stale && "Reconnect before relying on this policy for a decision.",
  ]
    .filter(Boolean)
    .join(" ");
  banner.classList.toggle("stale", Boolean(stale));
  banner.hidden = !policyId && !snapshot?.policies.length;

  const policy = snapshot?.policies.find((item) => item.id === policyId);
  content.replaceChildren();
  if (!policyId) {
    if (!snapshot?.policies.length) {
      append(
        content,
        "p",
        "No saved policies on this device. Open a policy online or use Save policy library.",
      );
      return;
    }
    const list = append(content, "ul", "");
    for (const item of snapshot.policies) {
      const row = append(list, "li", "");
      append(row, "a", item.title).href =
        "/offline-policies.html?post=" + item.id;
      append(row, "div", "Version " + item.version, "byline");
    }
  } else if (!policy || (revision && String(policy.revision) !== revision)) {
    heading.textContent = "Policy unavailable";
    append(
      content,
      "p",
      confirmedOnline
        ? "This version is unavailable in Saved policies. Open the portal to check the policy and its history."
        : "This version is unavailable on this device. Open it again when you’re online.",
    );
  } else {
    heading.textContent = policy.title;
    const article = append(content, "article", "");
    append(
      article,
      "p",
      "Version " +
        policy.version +
        " · Effective " +
        day.format(new Date(policy.effective_at)),
      "byline",
    );
    append(article, "div", policy.body, "policy-text");
    if (policy.version > 1 && policy.summary) {
      const details = append(article, "details", "");
      append(details, "summary", "What changed");
      append(details, "p", policy.summary);
    }
  }
}

async function talk(type) {
  const worker = navigator.serviceWorker?.controller;
  if (!worker) throw new Error("Offline storage is unavailable");
  const channel = new MessageChannel();
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      channel.port1.close();
      reject(new Error("Policy storage timed out"));
    }, 12000);
    channel.port1.onmessage = ({ data }) => {
      clearTimeout(timeout);
      channel.port1.close();
      if (data.ok) resolve(data.snapshot);
      else reject(new Error("Policy catalogue unavailable"));
    };
    worker.postMessage({ type }, [channel.port2]);
  });
}

async function refresh() {
  if (checking) return;
  checking = true;
  try {
    snapshot = await talk("refresh");
    render(Boolean(snapshot) || navigator.onLine);
  } catch {
    render(false);
  } finally {
    checking = false;
  }
}

async function start() {
  try {
    snapshot = await talk("read");
  } catch {
    // This page also works as an empty state before the service worker is ready.
  }
  if (!navigator.onLine) render(false);
  else await refresh();
}

window.addEventListener("offline", () => render(false));
window.addEventListener("online", refresh);
navigator.serviceWorker?.addEventListener("controllerchange", start);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && navigator.onLine)
    void refresh();
});
void start();
