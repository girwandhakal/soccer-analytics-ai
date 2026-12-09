import path from "node:path";
import type { NextConfig } from "next";

const FASTAPI_BASE_URL =
  process.env.FASTAPI_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  turbopack: {
    root: path.resolve(__dirname),
  },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${FASTAPI_BASE_URL}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
