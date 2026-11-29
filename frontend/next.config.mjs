/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // The browser talks to the API directly; this is only a dev convenience so
  // relative /api calls work when the web container is the only entry point.
  async rewrites() {
    const api = process.env.API_INTERNAL_URL ?? "http://api:8000";
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default nextConfig;
