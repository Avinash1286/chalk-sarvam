import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import tailwind from "@tailwindcss/postcss";

const judgeUrl = process.env.VITE_JUDGE_URL?.trim();
const judgeEnd = process.env.VITE_JUDGE_END;
if (
  judgeEnd &&
  (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(judgeEnd) ||
    !Number.isFinite(Date.parse(judgeEnd)) ||
    new Date(judgeEnd).toISOString() !== judgeEnd.replace("Z", ".000Z"))
) {
  throw Error(
    "VITE_JUDGE_END must be a UTC timestamp like 2027-01-05T16:55:00Z.",
  );
}
if (judgeUrl) {
  const address = new URL(judgeUrl);
  if (
    address.protocol !== "https:" ||
    address.username ||
    address.password ||
    address.search ||
    address.hash
  ) {
    throw Error(
      "VITE_JUDGE_URL must be a public HTTPS sign-in URL without credentials, query or fragment.",
    );
  }
}

// Only the gallery is an entry point. Studio's microphone script, environment
// and API proxy must never become part of a public build.
export default defineConfig({
  envDir: false,
  define: {
    "import.meta.env.VITE_JUDGE_URL": JSON.stringify(judgeUrl || ""),
    "import.meta.env.VITE_JUDGE_END": JSON.stringify(judgeEnd || ""),
    "import.meta.env.VITE_SHOWCASE_DEMO": JSON.stringify(
      process.env.VITE_SHOWCASE_DEMO === "1" ? "1" : "",
    ),
  },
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
