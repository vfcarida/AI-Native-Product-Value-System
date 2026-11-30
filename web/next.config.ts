import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  async headers() {
    const allowedFrameAncestors =
      process.env.PVS_WEB_FRAME_ANCESTORS?.trim() || "'self'";
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Content-Security-Policy",
            value: `frame-ancestors ${allowedFrameAncestors}`,
          },
        ],
      },
    ];
  },
};

export default nextConfig;
