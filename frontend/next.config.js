const backendUrl = process.env.API_BASE_URL || "/api-backend";

const nextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/:path*` }];
  },
};

module.exports = nextConfig;
