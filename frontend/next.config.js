const fs = require("fs");
const path = require("path");

function rootEnvValue(name) {
  const envPath = path.resolve(__dirname, "..", ".env");
  if (!fs.existsSync(envPath)) return "";
  const line = fs
    .readFileSync(envPath, "utf8")
    .split(/\r?\n/)
    .reverse()
    .find((entry) => entry.startsWith(`${name}=`) && entry.slice(name.length + 1).trim());
  return line ? line.slice(name.length + 1).trim() : "";
}

const backendUrl = process.env.API_BASE_URL || rootEnvValue("API_BASE_URL");

if (!backendUrl) {
  throw new Error("API_BASE_URL must be set in the environment or repository .env");
}

const nextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/:path*` }];
  },
};

module.exports = nextConfig;
