import * as pdfjs from './vendor/pdfjs/pdf.min.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('./vendor/pdfjs/pdf.worker.min.mjs', import.meta.url).href;

export function mountPdfPreview(host, url, status) {
  let alive = true;
  let observer, resize, frame, serial = 0;
  let items = [];
  const visible = new Set(), running = new Map();
  const documentTask = pdfjs.getDocument({ url, isEvalSupported: false, useWasm: false, useSystemFonts: true, enableXfa: false });
  const list = document.createElement('div');
  list.className = 'pdf-preview-pages';
  host.replaceChildren(list);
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
      const task = page.render({ canvas, viewport, transform: [ratio, 0, 0, ratio, 0, 0] });
      running.set(i, task);
      try {
        await task.promise;
        if (alive && revision === serial && Math.abs(i - current) <= 3) {
          item.replaceChildren(canvas);
          item.dataset.rendered = 'true';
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
        status('Preview incomplete. Open or download the original PDF.');
      }
    }
  }
  let doc;
  const pending = new Set();
  function refresh() {
    if (!alive || !doc) return;
    const top = host.getBoundingClientRect().top;
    const center = top + host.clientHeight / 2;
    const candidates = [...visible].sort((a, b) =>
      Math.abs(items[a].getBoundingClientRect().top - center + items[a].clientHeight / 2) -
      Math.abs(items[b].getBoundingClientRect().top - center + items[b].clientHeight / 2));
    current = candidates[0] ?? current;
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
  documentTask.promise.then(async pdf => {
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
    status(pdf.numPages + (pdf.numPages === 1 ? ' page' : ' pages'));
    observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const i = +entry.target.dataset.page;
        if (entry.isIntersecting) visible.add(i); else visible.delete(i);
      }
      schedule();
    }, { root: host });
    items.forEach(page => observer.observe(page));
    resize = new ResizeObserver(() => {
      if (Math.abs(host.clientWidth - width) < 2) return;
      width = host.clientWidth; serial++;
      for (const i of new Set([...retained, ...running.keys()])) clear(i);
      retained.clear();
      schedule();
    });
    resize.observe(host);
    schedule();
  }).catch(() => { if (alive) status('Preview unavailable. Open or download the original PDF.', true); });
  return () => {
    alive = false; serial++;
    if (frame) cancelAnimationFrame(frame);
    observer?.disconnect(); resize?.disconnect();
    for (const i of new Set([...retained, ...running.keys()])) clear(i);
    void documentTask.destroy().catch(() => {});
    host.replaceChildren();
  };
}
