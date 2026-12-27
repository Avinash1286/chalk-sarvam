import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import tailwind from "@tailwindcss/postcss";

// Only the gallery is an entry point. Studio's microphone script, environment
// and API proxy must never become part of a public build.
export default defineConfig({
  envDir: false,
  css: { postcss: { plugins: [tailwind()] } },
  plugins: [
    react(),
    {
      name: "chalk-icon",
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: "favicon.svg",
          source: readFileSync(
            new URL("../../studio/public/favicon.svg", import.meta.url),
          ),
        });
      },
    },
  ],
  build: { outDir: "../gallery-dist", emptyOutDir: true },
});
