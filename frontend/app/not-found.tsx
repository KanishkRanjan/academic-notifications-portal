import type { Metadata } from "next";
import Image from "next/image";

export const metadata: Metadata = { title: "Page not found · Campus" };

export default function NotFound() {
  return (
    <main className="not-found">
      <Image
        className="brand-mark"
        src="/newton-school-mark.svg"
        width={32}
        height={42}
        alt="Newton School of Technology"
      />
      <h1>Page not found</h1>
      <p className="muted">
        This address does not lead anywhere. It may be mistyped, or the page may
        have moved.
      </p>
      {/* A full load, so the portal starts fresh from its own address. */}
      <a className="button primary" href="/">
        Go to the overview
      </a>
    </main>
  );
}
