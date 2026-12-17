import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export for Amplify Hosting. cacheComponents/partialPrefetching are unsupported with export.
  output: "export",
  images: { unoptimized: true },
  turbopack: {
    // Repo root, so web/ can import the shared ../contract types and fixtures.
    root: path.join(__dirname, ".."),
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
