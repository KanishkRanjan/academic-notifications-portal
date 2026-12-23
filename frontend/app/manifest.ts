import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Campus · Academic Notifications",
    short_name: "Campus",
    description: "College updates and policies",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#ffffff",
    shortcuts: [
      { name: "Class card", url: "/class-card" },
      { name: "Inbox", url: "/inbox" },
      { name: "Examinations", url: "/examinations" },
    ].map((page) => ({
      ...page,
      icons: [{ src: "/campus-192.png", sizes: "192x192", type: "image/png" }],
    })),
    icons: [
      { src: "/campus-192.png", sizes: "192x192", type: "image/png" },
      { src: "/campus-512.png", sizes: "512x512", type: "image/png" },
      {
        src: "/campus-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
