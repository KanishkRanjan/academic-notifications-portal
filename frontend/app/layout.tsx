import type { Metadata, Viewport } from "next";
import "@fontsource-variable/mona-sans";
import "./grauity-tokens.css";
import "./globals.css";
export const metadata: Metadata = {
  referrer: "no-referrer",
  icons: {
    icon: { url: "/newton-school-mark.svg", type: "image/svg+xml" },
    apple: "/campus-192.png",
  },
  appleWebApp: { capable: true, title: "Campus", statusBarStyle: "default" },
  title: "Campus — Academic notifications",
  description: "Your college updates, policies and next steps in one place.",
};
export const viewport: Viewport = {
  themeColor: "#ffffff",
  // The page reaches the edges of the screen, and keeps clear of a phone's home bar itself.
  viewportFit: "cover",
};
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
