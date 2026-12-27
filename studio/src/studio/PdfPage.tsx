import { useEffect, useRef, useState } from "react";
import type {
  PDFDocumentProxy,
  PDFDocumentLoadingTask,
  RenderTask,
} from "pdfjs-dist";
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url";

// Keep both PDF.js and the worker local. Only draw the selected page, with
// no annotation links, embedded scripts or forms in the Studio DOM.
export function PdfPage({ id, number }: { id: string; number: number }) {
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

  return (
    <>
      {failed || failedPage === number ? (
        <p role="alert">
          Preview unavailable. Switch to extracted text to read this page.
        </p>
      ) : (
        painted !== number && <p role="status">Opening page {number}…</p>
      )}
      <canvas
        ref={canvas}
        role="img"
        hidden={painted !== number}
        aria-label={"PDF page " + number}
        className="mx-auto h-auto w-full max-w-3xl shadow-sm"
      />
    </>
  );
}
