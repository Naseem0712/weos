import * as pdfjs from './vendor/pdfjs/pdf.min.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('./vendor/pdfjs/pdf.worker.min.mjs', import.meta.url).href;

export function mountPdfPreview(host, url, status) {
  let alive = true;
  let resize, frame, serial = 0;
  const abort = new AbortController();
  let documentTask, pageCount, hasPainted = false;
  let items = [];
  const running = new Map();
  const list = document.createElement('div');
  list.className = 'pdf-preview-pages';
  let width = host.clientWidth;
  let current = 0;

  function clear(i) {
    running.get(i)?.cancel();
    const canvas = items[i]?.querySelector('canvas');
    if (canvas) { canvas.width = canvas.height = 0; canvas.remove(); }
    const item = items[i];
    if (item) item.dataset.rendered = '';
  }
  function schedule() {
    if (!alive || frame) return;
    frame = requestAnimationFrame(() => { frame = 0; refresh(); });
  }
  async function paint(i, doc, revision) {
    const item = items[i];
    try {
      const page = await doc.getPage(i + 1);
      if (!alive || revision !== serial || Math.abs(i - current) > 3) return;
      const natural = page.getViewport({ scale: 1 });
      item.style.aspectRatio = natural.width + ' / ' + natural.height;
      const scale = item.clientWidth / natural.width;
      if (!scale) return;
      const viewport = page.getViewport({ scale });
      const ratio = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(3e6 / (viewport.width * viewport.height)));
      const canvas = document.createElement('canvas');
      canvas.width = Math.ceil(viewport.width * ratio);
      canvas.height = Math.ceil(viewport.height * ratio);
      const canvasContext = canvas.getContext('2d', { alpha: false });
      if (!canvasContext) throw new Error('Canvas unavailable');
      const task = page.render({ canvasContext, viewport, transform: [ratio, 0, 0, ratio, 0, 0] });
      running.set(i, task);
      try {
        await task.promise;
        if (alive && revision === serial && Math.abs(i - current) <= 3) {
          item.replaceChildren(canvas);
          item.dataset.rendered = 'true';
          if (!hasPainted) {
            hasPainted = true;
            status(pageCount + (pageCount === 1 ? ' page' : ' pages'));
          }
        }
      } finally {
        running.delete(i);
        if (!canvas.isConnected) canvas.width = canvas.height = 0;
        page.cleanup();
      }
    } catch (error) {
      if (alive && revision === serial && error?.name !== 'RenderingCancelledException') {
        item.textContent = 'This page could not be displayed. Open or download the original PDF.';
        item.dataset.rendered = 'failed';
        status('Preview incomplete. Open or download the original PDF.', !hasPainted);
      }
    }
  }
  let doc;
  const pending = new Set();
  function refresh() {
    if (!alive || !doc) return;
    if (!host.clientWidth || !items.length) return;
    // Find the visible page from scroll geometry rather than waiting for an
    // intersection callback, which can be delayed in a newly shown mobile dialog.
    const top = host.getBoundingClientRect().top;
    const center = top + Math.min(host.clientHeight / 2, items[0].clientHeight / 2);
    let lo = 0, hi = items.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (items[mid].getBoundingClientRect().bottom < center) lo = mid + 1;
      else hi = mid;
    }
    current = lo;
    for (const i of [...running.keys()]) if (Math.abs(i - current) > 3) clear(i);
    for (const i of [...retained]) {
      if (Math.abs(i - current) > 3) { clear(i); retained.delete(i); }
    }
    for (const i of [current, current + 1, current - 1]) {
      if (!items[i] || items[i].dataset.rendered || pending.has(i) || pending.size >= 2) continue;
      pending.add(i);
      const revision = serial;
      paint(i, doc, revision).finally(() => {
        pending.delete(i);
        if (alive && revision === serial && items[i].dataset.rendered === 'true') retained.add(i);
        schedule();
      });
    }
  }
  const retained = new Set();
  host.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule);
  async function load() {
    // Keep the in-memory blob URL on the main thread. Transfer only its bytes
    // to PDF.js; the original URL stays intact for download and native open.
    const response = await fetch(url, { signal: abort.signal });
    if (!response.ok) throw new Error('PDF unavailable');
    const data = new Uint8Array(await response.arrayBuffer());
    if (!alive) return;
    documentTask = pdfjs.getDocument({
      data, isEvalSupported: false, useWasm: false, useSystemFonts: true,
      enableXfa: false, isOffscreenCanvasSupported: false, isImageDecoderSupported: false,
    });
    const pdf = await documentTask.promise;
    const first = await pdf.getPage(1);
    if (!alive) return;
    doc = pdf;
    const sample = first.getViewport({ scale: 1 });
    const fragment = document.createDocumentFragment();
    items = Array.from({ length: pdf.numPages }, (_, i) => {
      const page = document.createElement('div');
      page.className = 'pdf-preview-page';
      page.style.aspectRatio = sample.width + ' / ' + sample.height;
      page.setAttribute('role', 'img');
      page.setAttribute('aria-label', 'PDF page ' + (i + 1));
      page.dataset.page = i;
      fragment.appendChild(page);
      return page;
    });
    list.appendChild(fragment);
    host.replaceChildren(list);
    pageCount = pdf.numPages;
    if (typeof ResizeObserver === 'function') resize = new ResizeObserver(() => {
      if (Math.abs(host.clientWidth - width) < 2) return;
      width = host.clientWidth; serial++;
      for (const i of new Set([...retained, ...running.keys()])) clear(i);
      retained.clear();
      schedule();
    });
    resize?.observe(host);
    schedule();
  }
  void load().catch(() => { if (alive) status('Preview unavailable. Open or download the original PDF.', true); });
  return () => {
    alive = false; serial++;
    if (frame) cancelAnimationFrame(frame);
    abort.abort(); resize?.disconnect();
    host.removeEventListener('scroll', schedule);
    window.removeEventListener('resize', schedule);
    for (const i of new Set([...retained, ...running.keys()])) clear(i);
    if (documentTask) void documentTask.destroy().catch(() => {});
    host.replaceChildren();
  };
}
