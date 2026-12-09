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
    background_color: "#f4f6f9",
    theme_color: "#ffffff",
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
