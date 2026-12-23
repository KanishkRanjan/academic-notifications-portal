import { useEffect } from "react";
import { WifiOff } from "lucide-react";
import { collegeDate, collegeToday, clockLabel } from "../lib/documents";
import { moment } from "../lib/reports";
import { keepsPages, onReturn, useConnection } from "../lib/saved";
import { Drawing } from "./drawing";

const WEEK = 7 * 86_400_000;

/** One line under the top bar while the portal cannot be reached: how old the page is. */
export function NoConnection() {
  const { offline, updated } = useConnection();
  const at = updated && new Date(updated).toISOString();
  return (
    <div role="status">
      {offline && (
        <div className="no-connection">
          <WifiOff size={18} aria-hidden="true" />
          <strong>No connection</strong>
          {at && (
            <span>
              Updated{" "}
              {collegeDate(at) === collegeToday()
                ? `today, ${clockLabel(at)}`
                : moment(at)}
            </span>
          )}
          {updated && Date.now() - updated > WEEK && (
            <p>
              This is more than a week old. Reconnect before you rely on it.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** Takes the place of something that is not on this device, and opens it once it can be read. */
export function NotHere({ retry }: { retry: () => void }) {
  useEffect(() => onReturn(retry), [retry]);
  return (
    <div className="not-here">
      <Drawing viewBox="28 8 184 108">
        <path d="m46 82 30-56 54-6 58 46-52 42z" fill="#acd2ff" stroke="none" />
        <g transform="rotate(-6 112 64)">
          <rect x="84" y="16" width="56" height="94" rx="9" fill="white" />
          <path d="M104 24h16" strokeWidth="3" />
          <path d="M96 58c9-9 23-9 32 0m-25 9c5-5 13-5 18 0" strokeWidth="3" />
          <circle cx="112" cy="77" r="3" fill="#20232b" />
          <path d="M98 96h28" />
        </g>
        <circle cx="154" cy="84" r="18" fill="#ff9c54" />
        <path d="m147 77 14 14m0-14-14 14" stroke="white" strokeWidth="3" />
        <path d="M44 48h11m-5-5v10m132-12h11m-5-5v10" />
      </Drawing>
      <h2>
        {keepsPages() ? "Not on this device yet" : "This needs a connection"}
      </h2>
      {keepsPages() && (
        <p>
          Open this page once with a connection. After that you can read it any
          time.
        </p>
      )}
      <p className="muted small">It opens by itself when you’re back online.</p>
    </div>
  );
}
