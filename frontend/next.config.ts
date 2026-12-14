import type { NextConfig } from "next";

const isStaticExport = process.env.SF_STATIC_EXPORT === "1";

const nextConfig: NextConfig = {
  output: isStaticExport ? "export" : "standalone",
  distDir: process.env.SF_DIST_DIR || (isStaticExport ? ".next-static" : ".next"),
  ...(isStaticExport
    ? { trailingSlash: true, images: { unoptimized: true } }
    : { cacheComponents: true, partialPrefetching: true }),
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
