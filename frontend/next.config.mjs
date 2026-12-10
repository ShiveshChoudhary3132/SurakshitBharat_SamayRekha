/** Proxies /api/* to the local FastAPI so the browser talks to one origin. No external hosts. */
const backend = process.env.SR_BACKEND_URL || "http://127.0.0.1:8000";
export default {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};
