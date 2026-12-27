import { useEffect, useRef, useState } from "react";
import type {
  PDFDocumentProxy,
  PDFDocumentLoadingTask,
  RenderTask,
} from "pdfjs-dist";
import { quoteLines, validRect, type Rect, type Citation } from "./sources";
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url";

// Keep both PDF.js and the worker local. Only draw the selected page, with
// no annotation links, embedded scripts or forms in the Studio DOM.
export function PdfPage({
  id,
  number,
  citation,
}: {
  id: string;
  number: number;
  citation?: Citation;
}) {
  const [regions, setRegions] = useState<Rect[]>([]);
  const firstMark = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy>();
  const [failed, setFailed] = useState(false);
  const [painted, setPainted] = useState(0);
  const [failedPage, setFailedPage] = useState(0);

  useEffect(() => {
    let loading: PDFDocumentLoadingTask | undefined;
    let closed = false;
    async function read() {
      const lib = await import("pdfjs-dist");
      if (closed) return;
      lib.GlobalWorkerOptions.workerSrc = worker;
      loading = lib.getDocument({
        url: "/v1/documents/" + encodeURIComponent(id) + "/file",
        disableRange: true,
        useWasm: false,
        enableXfa: false,
        canvasMaxAreaInBytes: 32 * 1024 * 1024,
      });
      const loaded = await loading.promise;
      if (!closed) setPdf(loaded);
    }
    void read().catch(() => {
      if (!closed) setFailed(true);
    });
    return () => {
      closed = true;
      void loading?.destroy();
    };
  }, [id]);

  useEffect(() => {
    if (!pdf) return;
    let render: RenderTask | undefined;
    let closed = false;
    setPainted(0);
    setFailedPage(0);
    void pdf
      .getPage(number)
      .then(async (page) => {
        const target = canvas.current;
        if (closed || !target) return;
        const { width, height } = page.getViewport({ scale: 1 });
        const viewport = page.getViewport({
          scale: Math.min(1640 / width, 2800 / height),
        });
        target.width = viewport.width;
        target.height = viewport.height;
        render = page.render({ canvas: target, viewport });
        await render.promise;
        if (!closed) setPainted(number);
      })
      .catch(() => {
        if (!closed) setFailedPage(number);
      });
    return () => {
      closed = true;
      render?.cancel();
    };
  }, [pdf, number]);

  useEffect(() => {
    let closed = false;
    setRegions([]);
    if (!pdf || !citation || citation.page !== number) return;
    if (validRect(citation.box)) {
      setRegions([citation.box]);
      return;
    }
    void pdf
      .getPage(number)
      .then(async (page) => {
        const vp = page.getViewport({ scale: 1 });
        const { items } = await page.getTextContent();
        if (closed) return;
        const runs = items.flatMap((item) => {
          if (!("str" in item)) return [];
          const [, b, c, , x, y] = item.transform;
          // Avoid guessing coordinates for slanted or vertical writing.
          if (b || c || item.dir === "ttb") return [{ str: item.str }];
          const [u, v] = vp.convertToViewportPoint(x, y - item.height * 0.2);
          const [u2, v2] = vp.convertToViewportPoint(
            x + item.width,
            y + item.height * 0.85,
          );
          const rect: Rect = [
            Math.max(0, Math.min(u, u2) / vp.width),
            Math.max(0, Math.min(v, v2) / vp.height),
            Math.min(1, Math.max(u, u2) / vp.width),
            Math.min(1, Math.max(v, v2) / vp.height),
          ];
          return [{ str: item.str, rect }];
        });
        setRegions(quoteLines(runs, citation.quote));
      })
      .catch(() => {
        /* The cited excerpt remains readable beside the page. */
      });
    return () => {
      closed = true;
    };
  }, [pdf, citation, number]);

  useEffect(() => {
    if (painted !== number) return;
    const mark = firstMark.current;
    const viewport = canvas.current?.parentElement?.parentElement;
    if (viewport && citation)
      viewport.scrollTop = mark
        ? Math.max(0, mark.offsetTop - viewport.clientHeight / 3)
        : 0;
  }, [regions, number, painted, citation]);
  return (
    <>
      {failed || failedPage === number ? (
        <p role="alert">
          Preview unavailable.{" "}
          {citation
            ? "The excerpt is still available."
            : "Switch to extracted text to read this page."}
        </p>
      ) : (
        painted !== number && <p role="status">Opening page {number}…</p>
      )}
      <div className="relative mx-auto max-w-3xl">
        <canvas
          ref={canvas}
          role="img"
          hidden={painted !== number}
          aria-label={"PDF page " + number}
          className="mx-auto h-auto w-full max-w-3xl shadow-sm"
        />
        {painted === number &&
          regions.map(([x1, y1, x2, y2], i) => (
            <div
              key={i}
              ref={i === 0 ? firstMark : undefined}
              aria-hidden="true"
              className="pointer-events-none absolute rounded-sm bg-amber-300/45 mix-blend-multiply ring-1 ring-amber-400/75"
              style={{
                left: x1 * 100 + "%",
                top: y1 * 100 + "%",
                width: (x2 - x1) * 100 + "%",
                height: (y2 - y1) * 100 + "%",
              }}
            />
          ))}
      </div>
    </>
  );
}
