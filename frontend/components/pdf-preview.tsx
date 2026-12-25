"use client";
import { useEffect, useRef, useState } from "react";
import type {
  PDFDocumentLoadingTask,
  PDFDocumentProxy,
  RenderTask,
} from "pdfjs-dist";

export function PdfPreview({
  src,
  filename,
  highlight = null,
}: {
  src: string;
  filename: string;
  /** A box in PDF points from the page's top-left, outlined over the page and scrolled into view. */
  highlight?: { page: number; box: number[] } | null;
}) {
  const host = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [width, setWidth] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [scale, setScale] = useState(0);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (
      highlight &&
      pdf &&
      highlight.page >= 1 &&
      highlight.page <= pdf.numPages
    )
      setPage(highlight.page);
  }, [highlight, pdf]);
  useEffect(() => {
    if (highlight && scale && !loading)
      mark.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlight, scale, loading]);
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) =>
      setWidth(Math.floor(entries[0]?.contentRect.width ?? 0)),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let active = true;
    let task: PDFDocumentLoadingTask | null = null;
    setPdf(null);
    setPage(1);
    setError("");
    setLoading(true);
    void import("pdfjs-dist")
      .then((library) => {
        if (!active) return;
        library.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
        task = library.getDocument({
          url: src,
          cMapUrl: "/pdfjs/cmaps/",
          cMapPacked: true,
          standardFontDataUrl: "/pdfjs/standard_fonts/",
          wasmUrl: "/pdfjs/wasm/",
        });
        return task.promise.then((document) => {
          if (active) setPdf(document);
        });
      })
      .catch(() => {
        if (active) {
          setError(
            "Preview could not be loaded. Use the document link below to open or download the file.",
          );
          setLoading(false);
        }
      });
    return () => {
      active = false;
      if (task) void task.destroy().catch(() => {});
    };
  }, [src]);
  useEffect(() => {
    if (!pdf || !width || !canvas.current) return;
    let active = true;
    let render: RenderTask | null = null;
    setLoading(true);
    setError("");
    setText("");
    const target = canvas.current;
    void pdf
      .getPage(page)
      .then(async (document) => {
        if (!active) return;
        const natural = document.getViewport({ scale: 1 });
        const scale = Math.min(
          width / Math.max(1, natural.width),
          1200 / Math.max(1, natural.width),
          1800 / Math.max(1, natural.height),
        );
        const viewport = document.getViewport({ scale });
        setScale(scale);
        const density = Math.min(window.devicePixelRatio || 1, 2);
        target.width = Math.ceil(viewport.width * density);
        target.height = Math.ceil(viewport.height * density);
        target.style.width = `${viewport.width}px`;
        target.style.height = `${viewport.height}px`;
        render = document.render({
          canvas: target,
          viewport,
          transform: [density, 0, 0, density, 0, 0],
        });
        await render.promise;
        if (active) setLoading(false);
        const content = await document.getTextContent();
        if (active)
          setText(
            content.items
              .flatMap((item) => ("str" in item ? [item.str] : []))
              .join(" "),
          );
      })
      .catch(() => {
        if (active) {
          setError(
            "This page could not be rendered. Use the document link below.",
          );
          setLoading(false);
        }
      });
    return () => {
      active = false;
      render?.cancel();
    };
  }, [pdf, page, width]);
  return (
    <div
      className="pdf-reader"
      ref={host}
      aria-label={`PDF preview: ${filename}`}
    >
      <div className="pdf-reader-toolbar">
        <strong>{filename}</strong>
        <div>
          <button
            type="button"
            className="button"
            disabled={!pdf || page <= 1 || loading}
            onClick={() => setPage((p) => p - 1)}
          >
            Previous page
          </button>
          <span>
            Page {page}
            {pdf ? ` of ${pdf.numPages}` : ""}
          </span>
          <button
            type="button"
            className="button"
            disabled={!pdf || page >= pdf.numPages || loading}
            onClick={() => setPage((p) => p + 1)}
          >
            Next page
          </button>
        </div>
      </div>
      {loading && (
        <p role="status" className="fine-print">
          Loading PDF page…
        </p>
      )}
      {error && (
        <p role="status" className="notice">
          {error}
        </p>
      )}
      <div className="pdf-canvas-wrap">
        <canvas
          ref={canvas}
          aria-label={`${filename}, page ${page}`}
          role="img"
        />
        {highlight && highlight.page === page && scale > 0 && !loading && (
          <div
            ref={mark}
            className="pdf-highlight"
            aria-hidden="true"
            style={{
              left: highlight.box[0] * scale - 2,
              top: highlight.box[1] * scale - 2,
              width: (highlight.box[2] - highlight.box[0]) * scale + 4,
              height: (highlight.box[3] - highlight.box[1]) * scale + 4,
            }}
          />
        )}
      </div>
      {text && (
        <details className="pdf-page-text">
          <summary>Readable text from this page</summary>
          <p>{text}</p>
        </details>
      )}
    </div>
  );
}
