import { fileURLToPath } from "node:url";
import { createLogger, defineConfig, loadEnv } from "vite";

const logger = createLogger();
const logError = logger.error;
logger.error = (message, options) => {
  logError(message.replace(/(\/api\/v\d+\/search(?:\/previews)?)\?[^\s\x1b]+/g, "$1"), options);
};

// Keep the refresh cookie and VNPay return on the same host as the storefront.
const repoRoot = fileURLToPath(new URL("../", import.meta.url));
const storefront = loadEnv("development", repoRoot, "EMARKET_APP_ORIGIN").EMARKET_APP_ORIGIN
  ?? "http://127.0.0.1:5173";

export default defineConfig({
  customLogger: logger,
  plugins: [{
    name: "local-storefront-origin",
    apply: "serve",
    configureServer(server) {
      if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(storefront)) return;
      const { hostname, port } = new URL(storefront);
      const alias = hostname === "localhost" ? "127.0.0.1" : "localhost";
      server.middlewares.use((req, res, next) => {
        if (req.method !== "GET" || req.headers.host !== `${alias}:${port}` ||
            !req.headers.accept?.includes("text/html") || !req.url?.startsWith("/") ||
            req.url.startsWith("/api/")) return next();
        res.writeHead(302, { Location: storefront + req.url, "Cache-Control": "no-store" });
        res.end();
      });
    },
  }],
  server: {
    host: "127.0.0.1",
    strictPort: true,
    proxy: {
      "/api": {
        target: process.env.EMARKET_API_PROXY_TARGET ?? "http://127.0.0.1:8000",
        configure(proxy) {
          proxy.on("proxyReq", (outgoing, incoming) => {
            outgoing.setHeader("X-Forwarded-For", incoming.socket.remoteAddress ?? "127.0.0.1");
            outgoing.setHeader("X-Forwarded-Proto", incoming.socket.encrypted ? "https" : "http");
          });
        },
      },
    },
  },
});
