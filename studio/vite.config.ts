import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// Keep the private whiteboard on the Studio origin, including dev. Only the
// editor UI and the two sketch faces are needed for these lesson languages.
function boardFonts(): Plugin {
  const root = new URL(
    "../node_modules/@excalidraw/excalidraw/dist/prod/fonts/",
    import.meta.url,
  );
  const assets = new Map<string, string>();
  for (const family of ["Assistant", "Excalifont", "Virgil"]) {
    const dir = new URL(family + "/", root);
    for (const name of readdirSync(dir).filter((f) => f.endsWith(".woff2"))) {
      assets.set(
        "whiteboard/fonts/" + family + "/" + name,
        fileURLToPath(new URL(name, dir)),
      );
    }
  }
  let build = false;
  return {
    name: "local-board-fonts",
    // v0.18.1 appends an esm.sh source to every FontFace even with an explicit
    // asset path. Chromium checks those fallback URLs when the faces register.
    // Remove just the unconditional fallback in the pinned editor module.
    enforce: "pre",
    transform(code, id) {
      if (
        !id.includes("@excalidraw/excalidraw/") ||
        !code.includes("ASSETS_FALLBACK_URL")
      )
        return;
      const local = code.replace(
        /\w+\.push\(new URL\(\w+,\s*\w+\.ASSETS_FALLBACK_URL\)\)/g,
        "void 0",
      );
      if (local === code)
        this.error("Verify Excalidraw font loading for the installed version.");
      return { code: local, map: null };
    },
    configResolved(config) {
      build = config.command === "build";
    },
    buildStart() {
      if (build)
        for (const [fileName, path] of assets)
          this.emitFile({
            type: "asset",
            fileName,
            source: readFileSync(path),
          });
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = assets.get(req.url?.slice(1).split("?")[0] ?? "");
        if (!path) return next();
        res.setHeader("Content-Type", "font/woff2");
        res.end(readFileSync(path));
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), boardFonts()],
  optimizeDeps: { exclude: ["@excalidraw/excalidraw"] },
  server: {
    host: "127.0.0.1",
    proxy: { "/v1": "http://127.0.0.1:8793" },
  },
});
