import type { NextConfig } from "next";
import { portalPaths, workspaceTypes } from "./lib/content-navigation";
const config: NextConfig = {
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/sw.js",
        headers: [{ key: "Cache-Control", value: "no-cache" }],
      },
    ];
  },
  async rewrites() {
    const backend = process.env.DJANGO_ORIGIN || "http://127.0.0.1:8100";
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      ...Object.values(portalPaths)
        .filter((path) => path !== "/")
        .map((source) => ({
          source,
          destination: "/",
        })),
      {
        source: `/workspace/:section(${workspaceTypes.map((item) => item.slug).join("|")})/:status(published|unpublished)`,
        destination: "/",
      },
      { source: "/admin/:path*", destination: `${backend}/admin/:path*` },
    ];
  },
};
export default config;
