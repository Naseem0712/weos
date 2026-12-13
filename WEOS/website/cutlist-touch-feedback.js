/* Lightweight, device-local touch feedback. Never intercepts any action or scroll. */
(() => {
  'use strict';
  const touch = window.matchMedia?.('(any-pointer: coarse)');
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const buttonSelector = 'button, input[type="button"], input[type="submit"], input[type="reset"], [role="button"], [role="tab"], [role="switch"]:not(input[switch]), summary, a.btn, label.btn';
  const busyControl = '[disabled], :disabled, [aria-disabled="true"], [inert], [data-no-haptic]';
  const dragSurface = 'input, textarea, select, [contenteditable="true"], canvas, [data-no-haptic-scroll], #livePreview, .canvas-wrap, .svg-pan-surface';
  let lastPulse = -1000, finger, settle, moved = 0;
  function active() {
    return !document.hidden && !reduced?.matches && (touch?.matches || navigator.maxTouchPoints > 0);
  }
  function pulse(ms) {
    if (!active() || typeof navigator.vibrate !== 'function' || performance.now() - lastPulse < 115 ||
        navigator.userActivation?.hasBeenActive === false) return;
    lastPulse = performance.now();
    try { navigator.vibrate(ms); } catch (_) {}
  }
  function resetScroll() {
    finger = null;
    moved = 0;
    clearTimeout(settle);
  }
  document.addEventListener('click', event => {
    if (!event.isTrusted || !active() || event.detail === 0 ||
        (event.pointerType && event.pointerType !== 'touch' && event.pointerType !== 'pen')) return;
    const target = event.target?.closest?.(buttonSelector);
    if (!target || target.closest(busyControl) || target.matches('label:has(input[switch])')) return;
    resetScroll();
    pulse(9);
    // On browsers without an arbitrary-button vibration API, still give
    // immediate visual feedback and leave native switches entirely native.
    try { target.animate?.([{filter:'brightness(.91)'}, {filter:'none'}], {duration:120,easing:'ease-out'}); } catch (_) {}
  }, {passive:true,capture:true});

  document.addEventListener('touchstart', event => {
    resetScroll();
    if (!event.isTrusted || !active() || typeof navigator.vibrate !== 'function' || event.touches.length !== 1 ||
        event.target?.closest?.(dragSurface)) return;
    finger = {x:event.touches[0].clientX,y:event.touches[0].clientY,last:performance.now(),released:false,scrolling:false};
  }, {passive:true,capture:true});
  document.addEventListener('touchmove', event => {
    if (!finger || event.touches.length !== 1 || !event.isTrusted) return;
    const point = event.touches[0];
    const dy = Math.abs(point.clientY - finger.y), dx = Math.abs(point.clientX - finger.x);
    if (dx > 25 && dx > dy) { resetScroll(); return; }
    moved = Math.max(moved,dy);
    finger.last = performance.now();
  }, {passive:true,capture:true});
  const release = event => {
    if (!event.isTrusted || !finger) return;
    if (moved < 36) { resetScroll(); return; }
    finger.released = true;
    if (finger.scrolling) queueSettle();
  };
  document.addEventListener('touchend', release, {passive:true,capture:true});
  document.addEventListener('touchcancel', release, {passive:true,capture:true});
  function queueSettle() {
    clearTimeout(settle);
    settle = setTimeout(() => {
      if (!finger || !finger.released || !finger.scrolling || moved < 36) return;
      pulse(6);
      resetScroll();
    }, 165);
  }
  document.addEventListener('scroll', event => {
    if (!finger || !active() || performance.now() - finger.last > (finger.scrolling ? 650 : 320) ||
        event.target?.closest?.(dragSurface)) return;
    if (moved < 36) return;
    finger.scrolling = true;
    finger.last = performance.now();
    if (finger.released) queueSettle();
  }, {passive:true,capture:true});
  document.addEventListener('visibilitychange', () => { if (document.hidden) resetScroll(); });
})();
