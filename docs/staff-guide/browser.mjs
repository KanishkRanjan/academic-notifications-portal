// Drives Chrome for pictures.mjs. Buttons and fields are found by the name that is on the screen, so a
// renamed one stops the run.
import { spawn } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { GUIDE_URL, GUIDE_SESSION, GUIDE_CHROME, GUIDE_WORK, GUIDE_PORT } =
  process.env;
const port = Number(GUIDE_PORT ?? 9391);
const profile = join(GUIDE_WORK, `chrome-${port}`);
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const chrome = spawn(
  GUIDE_CHROME,
  [
    "--headless=new",
    "--no-first-run",
    "--hide-scrollbars",
    `--user-data-dir=${profile}`,
    `--remote-debugging-port=${port}`,
    "about:blank",
  ],
  { stdio: "ignore" },
);
async function close(code) {
  chrome.kill();
  await wait(400);
  rmSync(profile, { recursive: true, force: true });
  process.exit(code);
}

let target;
for (let i = 0; i < 40 && !target; i++) {
  await wait(250);
  target = await fetch(`http://127.0.0.1:${port}/json`)
    .then((r) => r.json())
    .then((all) => all.find((x) => x.type === "page"))
    .catch(() => undefined);
}
if (!target) {
  console.log("Chrome did not start.");
  await close(1);
}
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve) => (socket.onopen = resolve));
const waiting = new Map();
let calls = 0;
socket.onerror = () => close(1);
socket.onmessage = (event) => {
  const reply = JSON.parse(event.data);
  waiting.get(reply.id)?.(reply);
  waiting.delete(reply.id);
};
async function send(method, params = {}) {
  const id = ++calls;
  const reply = await new Promise((resolve) => {
    waiting.set(id, resolve);
    socket.send(JSON.stringify({ id, method, params }));
  });
  if (reply.error) throw new Error(`${method}: ${reply.error.message}`);
  return reply.result;
}

/** Runs a function in the page, with values as its arguments. */
async function inPage(fn, ...values) {
  const reply = await send("Runtime.evaluate", {
    expression: `(${fn})(...${JSON.stringify(values)})`,
    awaitPromise: true,
    returnByValue: true,
  });
  if (reply.exceptionDetails)
    throw new Error(reply.exceptionDetails.exception?.description);
  return reply.result.value;
}
async function until(what, fn, ...values) {
  for (let i = 0; i < 80; i++) {
    if (await inPage(fn, ...values)) return;
    await wait(150);
  }
  throw new Error(
    `Not on the screen: ${what}\n${await inPage(() => `${location.href}\n${(document.querySelector("[role=dialog]") ?? document.querySelector("main")).innerText.slice(0, 1500)}`)}`,
  );
}

// What the page's own words lead to. The front dialog wins over the page behind it.
await send("Page.enable");
await send("Page.addScriptToEvaluateOnNewDocument", {
  source: `
    window.guideRoot = () => [...document.querySelectorAll('[role=dialog], dialog[open]')].pop() ?? document.body;
    window.guideWords = (e) => (e.getAttribute('aria-label') || e.innerText || '').replace(/\\s+/g, ' ').trim();
    window.guidePress = (words) => {
      const all = [...guideRoot().querySelectorAll('button, a, summary, [role=tab], [role=option], [role=menuitem], input[type=checkbox], label:has(input[type=checkbox]), label:has(input[type=radio])')]
        .filter((e) => e.getClientRects().length && !e.disabled);
      return all.find((e) => guideWords(e) === words || e.innerText.replace(/\\s+/g, ' ').trim() === words)
        ?? all.find((e) => guideWords(e).startsWith(words) || e.innerText.replace(/\\s+/g, ' ').trim().startsWith(words))
        ?? all.find((e) => guideWords(e).endsWith(words));
    };
    window.guideField = (label) => {
      const l = [...guideRoot().querySelectorAll('label, .field')].find((e) => e.getClientRects().length && e.innerText.trim().startsWith(label) && e.querySelector('input, select, textarea'));
      return l?.querySelector('input, select, textarea') ?? guideRoot().querySelector('[aria-label="' + label + '"]');
    };`,
});

const cookie = { name: "sessionid", value: GUIDE_SESSION, url: GUIDE_URL };

export const page = {
  wait,
  /** Leaves the account, or comes back to it. */
  signOut: () =>
    send("Network.deleteCookies", { name: cookie.name, url: cookie.url }),
  signIn: () => send("Network.setCookie", cookie),
  async open(path) {
    await send("Page.navigate", { url: GUIDE_URL + path });
    await wait(300);
    await until(
      path,
      () =>
        !!document.querySelector("main h1, main h2") &&
        !document.querySelector(".loading") &&
        ![...document.querySelectorAll("main [role=status]")].some((e) =>
          /^(Loading|Opening|Checking)/.test(e.innerText),
        ),
    );
    await wait(400);
  },
  async press(words) {
    await until(`button “${words}”`, (w) => !!guidePress(w), words);
    await inPage((w) => guidePress(w).click(), words);
    await wait(350);
  },
  async fill(label, value) {
    await until(`field “${label}”`, (l) => !!guideField(l), label);
    await inPage(
      (l, v) => {
        const field = guideField(l);
        const kind =
          field.tagName === "SELECT"
            ? HTMLSelectElement
            : field.tagName === "TEXTAREA"
              ? HTMLTextAreaElement
              : HTMLInputElement;
        const known =
          field.tagName === "SELECT"
            ? [...field.options].find((o) => o.text.trim().startsWith(v))?.value
            : v;
        if (known === undefined) throw new Error(`No choice “${v}” in “${l}”`);
        Object.getOwnPropertyDescriptor(kind.prototype, "value").set.call(
          field,
          known,
        );
        field.dispatchEvent(new Event("input", { bubbles: true }));
        field.dispatchEvent(new Event("change", { bubbles: true }));
      },
      label,
      value,
    );
    await wait(120);
  },
  async upload(...files) {
    const { root } = await send("DOM.getDocument");
    const { nodeId } = await send("DOM.querySelector", {
      nodeId: root.nodeId,
      selector: "input[type=file]",
    });
    await send("DOM.setFileInputFiles", { nodeId, files });
    await wait(200);
  },
  /** Waits until these words are on the screen. */
  see: (words) =>
    until(
      `“${words}”`,
      (w) => guideRoot().innerText.replace(/\s+/g, " ").includes(w),
      words,
    ),
  text: () => inPage(() => guideRoot().innerText),
  ask: inPage,
  /** Saves the part of the page from one selector to the end of another. */
  async picture(
    name,
    {
      from = "main",
      to = from,
      width = 860,
      height,
      pad = 24,
      below = pad,
    } = {},
  ) {
    await send("Emulation.setDeviceMetricsOverride", {
      width,
      height: 1400,
      deviceScaleFactor: 2,
      mobile: false,
    });
    await wait(500);
    const box = await inPage(
      (a, b, space, under, tall) => {
        document
          .querySelectorAll("nextjs-portal")
          .forEach((element) => element.remove());
        document.activeElement?.blur();
        scrollTo(0, 0);
        const visible = (s) =>
          [...document.querySelectorAll(s)].filter(
            (e) => e.getClientRects().length,
          );
        const first = visible(a)[0]?.getBoundingClientRect();
        const last = visible(b).pop()?.getBoundingClientRect();
        if (!first || !last) return null;
        const x = Math.max(0, Math.min(first.left, last.left) - space);
        const y = Math.max(0, first.top - (a === "main" ? 0 : space));
        return {
          x,
          y,
          width:
            Math.min(innerWidth, Math.max(first.right, last.right) + space) - x,
          height: tall ?? last.bottom + under - y,
          scale: 1,
        };
      },
      from,
      to,
      pad,
      below,
      height,
    );
    if (!box) throw new Error(`Nothing to picture for ${name}: ${from}`);
    const { data } = await send("Page.captureScreenshot", {
      format: "png",
      clip: box,
      captureBeyondViewport: true,
    });
    writeFileSync(
      join(here, "pictures", `${name}.png`),
      Buffer.from(data, "base64"),
    );
    console.log(
      `${name}.png  ${Math.round(box.width)} × ${Math.round(box.height)}`,
    );
  },
};

export const day = (add) => {
  const date = new Date();
  date.setDate(date.getDate() + add);
  return date.toLocaleDateString("en-CA");
};
/** The Monday of the week that is this many weeks away. */
export const monday = (weeks) =>
  day(weeks * 7 - ((new Date().getDay() + 6) % 7));

/** Signs in, does the tasks one after another, and closes Chrome. */
export async function run(tasks) {
  setTimeout(() => {
    console.log("Stopped: the pictures took more than four minutes.");
    close(1);
  }, 240_000);
  try {
    mkdirSync(join(here, "pictures"), { recursive: true });
    await page.signIn();
    await send("Emulation.setDeviceMetricsOverride", {
      width: 860,
      height: 1400,
      deviceScaleFactor: 2,
      mobile: false,
    });
    for (const task of tasks) await task();
    await close(0);
  } catch (error) {
    console.log(error.message);
    await close(1);
  }
}
