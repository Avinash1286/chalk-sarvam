import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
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
      name: "chalk-public-assets",
      generateBundle() {
        // Only the reviewed two-page example belongs in the public site.
        const fileName = "neurons-study-notes.pdf";
        const source = readFileSync(new URL(fileName, import.meta.url));
        if (
          createHash("sha256").update(source).digest("hex") !==
          "d6db8524b887e3f500943baab88b356d3504b9e5ec9fffafc67b05d8be90d54a"
        )
          throw Error("Review the study notes before publishing.");
        this.emitFile({ type: "asset", fileName, source });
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
