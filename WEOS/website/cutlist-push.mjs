const SW = '/cutlist-push-sw.js';
const OPT_IN = 'cutlist.push.opted-in';
const ios = () => /iPad|iPhone|iPod/.test(navigator.userAgent || '') ||
  (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const standalone = () => navigator.standalone || window.matchMedia?.('(display-mode: standalone)')?.matches;
const supported = () => window.isSecureContext && 'serviceWorker' in navigator &&
  'Notification' in window && 'PushManager' in window && (!ios() || standalone());
const optedIn = () => { try { return localStorage.getItem(OPT_IN) === 'yes'; } catch (_) { return false; } };
const setOptIn = enabled => {
  try { if (enabled) localStorage.setItem(OPT_IN, 'yes'); else localStorage.removeItem(OPT_IN); } catch (_) {}
};
const decode = value => {
  const normalized = String(value).replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(normalized + '='.repeat((4 - normalized.length % 4) % 4)), x => x.charCodeAt(0));
};
const delayLimit = (promise, ms, message) => {
  let timeout;
  return Promise.race([promise, new Promise((_, reject) => {
    timeout = setTimeout(() => reject(new Error(message)), ms);
  })]).finally(() => clearTimeout(timeout));
};

export function configureCutListPush({api, session}) {
  let prepared, setup, boundToken, boundEndpoint, count = 0, epoch = 0;
  const sessionStill = (token, turn) => !!token && session() === token && epoch === turn;

  function prewarm() {
    if (prepared) return Promise.resolve(prepared);
    if (!setup) setup = Promise.all([
      navigator.serviceWorker.register(SW, {scope:'/', updateViaCache:'none'})
        .then(() => delayLimit(navigator.serviceWorker.ready, 5000, 'Device notifications are still loading. Try again.')),
      api('/api/push/vapid-key'),
    ]).then(([reg, result]) => {
      if (!reg.pushManager || !result?.publicKey) throw new Error('Device notifications are temporarily unavailable.');
      const key = decode(result.publicKey);
      if (key.length !== 65) throw new Error('Could not start device notifications.');
      prepared = {reg,key};
      return prepared;
    }).finally(() => { setup = undefined; });
    return setup;
  }

  async function bind(sub, token, turn) {
    if (!sessionStill(token, turn)) throw new Error('Sign in again to enable alerts for this workspace.');
    if (boundToken !== token || boundEndpoint !== sub.endpoint) {
      await api('/api/push/subscription', {method:'POST', body:sub.toJSON(), timeoutMs:7000});
      if (!sessionStill(token, turn)) throw new Error('Your workspace changed. Enable alerts again.');
      boundToken = token;
      boundEndpoint = sub.endpoint;
    }
  }

  async function applyBadge(value) {
    try {
      if (!value) await navigator.clearAppBadge?.();
      else await navigator.setAppBadge?.(value);
    } catch (_) {}
  }

  async function setBadge(value) {
    count = Number.isSafeInteger(value) && value >= 0 ? value : 0;
    const token = session();
    if (!token || !supported() || Notification.permission !== 'granted' || !optedIn()) return applyBadge(0);
    if (boundToken !== token) {
      const state = await status();
      if (!state.enabled || token !== session()) return applyBadge(0);
    }
    return applyBadge(count);
  }

  async function status() {
    const token = session(), turn = epoch;
    if (!token) return {available:false, enabled:false, message:'Log in to enable device alerts.'};
    if (!supported()) return {available:false, enabled:false,
      message:ios() && !standalone() ? 'Add CutList to your iPhone Home Screen, then open it from its icon to enable alerts.' :
      'This browser does not support device alerts. In-app alerts still work.'};
    if (Notification.permission === 'denied') return {available:false, enabled:false,
      message:'Notifications are blocked in this device’s settings. In-app alerts still work.'};
    try {
      const {reg} = await prewarm();
      const sub = optedIn() ? await reg.pushManager.getSubscription() : null;
      if (sub && Notification.permission === 'granted') {
        try {
          await bind(sub,token,turn);
        } catch (e) {
          if (e?.httpStatus !== 409 || !sessionStill(token,turn)) throw e;
          await sub.unsubscribe().catch(() => {});
          setOptIn(false);
          await applyBadge(0);
          return {available:true, enabled:false, message:'Alerts for the previous workspace were turned off on this device. Enable them here if you want.'};
        }
        return {available:true, enabled:true, message:'Device alerts are on.'};
      }
      return {available:true, enabled:false, message:'Enable alerts to see new requests when CutList is closed.'};
    } catch (_) {
      return {available:true, enabled:false, message:'Device alerts could not connect. In-app alerts still work.'};
    }
  }

  async function enable() {
    const token = session(), turn = epoch;
    if (!token || !supported() || Notification.permission === 'denied') {
      throw new Error((await status()).message);
    }
    // When prewarmed, call subscribe directly from the user gesture (iOS).
    let ready = prepared, sub;
    try {
      if (ready) {
        sub = await ready.reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:ready.key});
      } else {
        if (Notification.permission === 'default' && await Notification.requestPermission() !== 'granted') {
          throw new Error('Device notifications were not allowed.');
        }
        ready = await prewarm();
        sub = await ready.reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:ready.key});
      }
      await bind(sub,token,turn);
    } catch (e) {
      if (e?.httpStatus === 409 && sub && sessionStill(token,turn)) {
        // The device was bound to a different workspace. Retire the old
        // subscription at the provider before offering a new opt-in.
        await sub.unsubscribe().catch(() => {});
        setOptIn(false);
        await applyBadge(0);
        throw new Error('Cleared this device’s old workspace alerts. Tap Enable again for this workspace.');
      }
      if (e?.name === 'NotAllowedError' && Notification.permission !== 'denied') {
        throw new Error('Tap Enable again once the device is ready.');
      }
      throw new Error(e?.message || 'Device notifications could not be enabled.');
    }
    setOptIn(true);
    await applyBadge(count);
    return {available:true, enabled:true, message:'Device alerts are on.'};
  }

  async function disable() {
    const token = session();
    ++epoch;
    setOptIn(false);
    boundToken = boundEndpoint = undefined;
    const badge = applyBadge(0);
    if (!('serviceWorker' in navigator)) {
      await badge;
      return {available:false, enabled:false};
    }
    const reg = prepared?.reg || await navigator.serviceWorker.getRegistration('/');
    const sub = await reg?.pushManager?.getSubscription();
    if (sub) {
      const retire = token && token === session() ? api('/api/push/subscription',
        {method:'DELETE', body:{endpoint:sub.endpoint}, timeoutMs:3500}) : Promise.resolve();
      const [server, device] = await Promise.allSettled([retire, sub.unsubscribe()]);
      if (server.status === 'rejected' && device.status === 'rejected') {
        await badge;
        throw new Error('Could not turn off device alerts. Try again or turn them off in device settings.');
      }
    }
    await badge;
    return {available:supported(), enabled:false, message:'Device alerts are off.'};
  }

  async function testAlert() {
    const token = session();
    if (!(await status()).enabled || token !== session() || !boundEndpoint)
      throw new Error('Enable alerts on this device first.');
    return api('/api/push/test', {method:'POST',body:{endpoint:boundEndpoint},timeoutMs:10000});
  }
  return {enable, disable, setBadge, status, testAlert, disconnectForLogout:disable};
}
