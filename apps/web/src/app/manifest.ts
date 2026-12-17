import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "HYD Studio",
    short_name: "HYD Studio",
    description: "Interior project operations",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#f3f4f2",
    theme_color: "#252823",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
