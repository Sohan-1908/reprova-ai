import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";

import type { Region } from "./api";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

interface Props {
  url: string;
  page: number;
  pageCount: number;
  onPageChange: (page: number) => void;
  highlights: Region[];
}

export function PdfViewer({ url, page, pageCount, onPageChange, highlights }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const firstHighlight = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [renderedPage, setRenderedPage] = useState(0);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.min(entry.contentRect.width, 900));
    });
    observer.observe(container.current!);
    return () => observer.disconnect();
  }, []);

  const onPage = highlights.filter((region) => region.page === page);
  useEffect(() => {
    if (renderedPage === page) firstHighlight.current?.scrollIntoView({ block: "center" });
  }, [renderedPage, page, highlights]);

  const button = "rounded border border-slate-400 bg-white px-3 py-1 disabled:opacity-40";
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-center gap-3 border-b border-slate-200 bg-white py-2 text-sm">
        <button
          type="button"
          className={button}
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          Previous
        </button>
        <span>
          Page {page} of {pageCount}
        </span>
        <button
          type="button"
          className={button}
          disabled={page >= pageCount}
          onClick={() => onPageChange(page + 1)}
        >
          Next
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-slate-200 p-4">
        <div ref={container}>
          <Document
            file={url}
            loading={<p className="text-slate-700">Loading PDF…</p>}
            error={
              <p role="alert" className="text-red-700">
                The PDF could not be shown.
              </p>
            }
          >
            {width > 0 && (
              <div className="relative mx-auto w-fit shadow">
                <Page
                  pageNumber={page}
                  width={width}
                  renderAnnotationLayer={false}
                  onRenderSuccess={() => setRenderedPage(page)}
                />
                {onPage.map((region, index) => (
                  <div
                    key={index}
                    ref={index === 0 ? firstHighlight : undefined}
                    data-testid="highlight"
                    className="pointer-events-none absolute z-10 bg-amber-300/40"
                    style={{
                      left: `${region.x0 * 100}%`,
                      top: `${region.y0 * 100}%`,
                      width: `${(region.x1 - region.x0) * 100}%`,
                      height: `${(region.y1 - region.y0) * 100}%`,
                    }}
                  />
                ))}
              </div>
            )}
          </Document>
        </div>
      </div>
    </div>
  );
}
