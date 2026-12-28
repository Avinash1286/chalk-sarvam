import { useState } from "react";
import { BookOpen, Loader2 } from "lucide-react";

export type Concept = {
  id: string;
  title: string;
  summary: string;
  pages: number[];
  prerequisites: string[];
};
export type AnalysisStatus = "idle" | "queued" | "running" | "ready" | "failed";
export type DocumentText = {
  id: string;
  title: string;
  status: AnalysisStatus;
  pages: { number: number; text: string; needsOcr: boolean }[];
  concepts?: Concept[];
};

// Source language controls how Sarvam Vision reads the document. A learner
// can independently choose the language of the narration in Studio.
const sources = {
  "en-IN": "English",
  indic: "Indic · auto-detect",
  "as-IN": "Assamese",
  "bn-IN": "Bengali",
  "brx-IN": "Bodo",
  "doi-IN": "Dogri",
  "gu-IN": "Gujarati",
  "hi-IN": "Hindi",
  "kn-IN": "Kannada",
  "ks-IN": "Kashmiri",
  "kok-IN": "Konkani",
  "mai-IN": "Maithili",
  "ml-IN": "Malayalam",
  "mni-IN": "Manipuri",
  "mr-IN": "Marathi",
  "ne-IN": "Nepali",
  "od-IN": "Odia",
  "pa-IN": "Punjabi",
  "sa-IN": "Sanskrit",
  "sat-IN": "Santali",
  "sd-IN": "Sindhi",
  "ta-IN": "Tamil",
  "te-IN": "Telugu",
  "ur-IN": "Urdu",
};

export function NoteConcepts({
  detail,
  enabled,
  blocked,
  onAnalyze,
  onPage,
}: {
  detail: DocumentText;
  enabled: boolean;
  blocked: boolean;
  onAnalyze: (language: string) => void;
  onPage: (number: number) => void;
}) {
  const [language, setLanguage] = useState("en-IN");
  const [consent, setConsent] = useState(false);
  const { status, concepts, pages } = detail;
  if (status === "queued" || status === "running") {
    return (
      <div className="my-8 text-center text-sm" role="status">
        <Loader2 size={22} aria-hidden className="mx-auto mb-3 animate-spin" />
        <strong>
          {status === "queued"
            ? "Waiting for a private worker…"
            : "Reading your notes and finding key concepts…"}
        </strong>
        <p className="mt-1 text-muted-foreground">
          You can close this window and reopen the PDF later.
        </p>
      </div>
    );
  }
  if (status === "failed" || (status === "ready" && !concepts?.length)) {
    return (
      <p role="alert" className="rounded-lg bg-card p-4">
        Analysis couldn’t finish. The original PDF is still available. Ask the
        Studio operator to check the provider receipts before trying again.
      </p>
    );
  }
  if (status === "ready" && concepts) {
    const titles = new Map(concepts.map((c) => [c.id, c.title]));
    return (
      <section>
        <h3 className="mb-2 text-base font-semibold">Key concepts</h3>
        <p className="mb-4 text-muted-foreground">
          Check each idea against the linked pages in your PDF.
        </p>
        <ol className="grid grid-cols-1 gap-3 wrap-anywhere">
          {concepts.map((c, i) => (
            <li key={c.id} className="rounded-xl border bg-card p-4">
              <div className="flex items-baseline gap-2">
                <span className="text-xs font-medium text-muted-foreground">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <h4 className="min-w-0 font-semibold" dir="auto">
                  {c.title}
                </h4>
              </div>
              <p className="mt-1 leading-relaxed" dir="auto">
                {c.summary}
              </p>
              {c.prerequisites.length > 0 && (
                <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
                  Builds on{" "}
                  {c.prerequisites.map((id) => titles.get(id) ?? id).join(", ")}
                </p>
              )}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {c.pages.map((page) => (
                  <button
                    key={page}
                    type="button"
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-muted px-2.5 text-xs font-medium hover:bg-accent"
                    onClick={() => onPage(page)}
                  >
                    <BookOpen size={14} aria-hidden />
                    Page {page}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ol>
      </section>
    );
  }
  const flagged = pages.filter((p) => p.needsOcr).length;
  const disabled = !enabled || blocked;
  return (
    <section className="rounded-xl bg-card p-4 sm:p-5">
      <h3 className="text-base font-semibold">
        Find the ideas that connect these pages
      </h3>
      <p className="mt-2 leading-relaxed">
        Your private worker will send the extracted text to Sarvam 105B to
        identify concepts and create practice questions.{" "}
        {flagged === 0
          ? "No pages are flagged for optical character recognition."
          : flagged === 1
            ? "One page needs a closer look. Sarvam Vision will receive that PDF page for optical character recognition."
            : flagged +
              " pages need a closer look. Sarvam Vision will receive those PDF pages for optical character recognition."}
      </p>
      <p className="mt-2 leading-relaxed text-muted-foreground">
        Analysis uses provider credits. Sarvam may retain the submitted
        material. Only continue if you have permission to share it.
      </p>
      <label className="my-4 block text-sm font-medium">
        Document language
        <select
          className="mt-1 block min-h-10 w-full max-w-xs rounded-lg border bg-card px-2.5"
          disabled={disabled}
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
        >
          {Object.entries(sources).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label className="flex min-h-10 items-center gap-2">
        <input
          type="checkbox"
          className="size-4 shrink-0 accent-primary"
          checked={consent}
          disabled={disabled}
          onChange={(e) => setConsent(e.target.checked)}
        />
        I agree to paid analysis with Sarvam
      </label>
      <button
        type="button"
        className="mt-2 min-h-10 rounded-xl bg-primary px-4 font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        disabled={disabled || !consent}
        onClick={() => {
          setConsent(false);
          onAnalyze(language);
        }}
      >
        Analyze notes
      </button>
      {!enabled && (
        <p className="mt-2 text-xs text-muted-foreground">
          Turn on paid generation in private Studio to analyze notes.
        </p>
      )}
    </section>
  );
}
