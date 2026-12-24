import {sourceChannel,pageLabel,queueMarketing,pruneMarketing} from './marketing-usage.mjs';
import {handleEnquiry, pruneEnquiries, retryEnquiryNotifications} from './enquiry.mjs';
// Optional same-host route adapter. Deploy only on narrowly scoped routes.
// PAGES_ORIGIN must be a trusted Cloudflare Pages deployment origin.
export function isMarketingPath(pathname) {
  return pathname === '/software' || pathname.startsWith('/software/') || pathname === '/sitemap.xml';
}
export default {
  async fetch(request, env, ctx) {
    const live = new URL(request.url);
    if (!isMarketingPath(live.pathname)) return live.origin === 'https://weos.allukraft.com' ? fetch(request) : new Response('Not found',{status:404,headers:{'X-Robots-Tag':'noindex'}});
    if (live.pathname === '/software/enquiry' && request.method === 'POST') return handleEnquiry(request,env,ctx);
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return new Response('Method not allowed', {status:405,headers:{Allow:'GET, HEAD'}});
    }
    let pages;
    try {
      pages = new URL(env.PAGES_ORIGIN);
      if (pages.protocol !== 'https:' || pages.hostname === live.hostname ||
          pages.username || pages.password || pages.pathname !== '/' ||
          pages.search || pages.hash) throw Error('invalid origin');
    } catch (_) {return new Response('Marketing origin unavailable',{status:503});}
    const target = new URL(live.pathname, pages);
    // Never forward user cookies, authorization, session, identifying or query data.
    // Marketing pages are public static assets and do not need these.
    const safe = new Headers();
    for (const name of ['accept','accept-language','range','if-none-match','if-modified-since']) {
      const value = request.headers.get(name);if(value) safe.set(name,value);
    }
    let upstream;
    try {upstream = await fetch(target,{method:request.method,headers:safe,redirect:'manual'});}
    catch (_) {return new Response('Marketing origin unavailable',{status:502});}
    const headers = new Headers(upstream.headers);
    headers.delete('set-cookie');
    if(live.origin==='https://weos.allukraft.com')headers.delete('x-robots-tag');else headers.set('X-Robots-Tag','noindex'); // Preserve production canonical/preview isolation.
    if (upstream.status>=300 && upstream.status<400 && headers.has('location')) {
      const redirected = new URL(headers.get('location'),target);
      if (redirected.origin !== pages.origin || !isMarketingPath(redirected.pathname)) {
        return new Response('Unexpected marketing redirect',{status:502});
      }
      redirected.protocol=live.protocol;redirected.host=live.host;
      if(sourceChannel(live)==='weos_mcp')redirected.search='?source=weos_mcp';else redirected.search='';
      headers.set('location',redirected.toString());
    }
    const page=pageLabel(live.pathname);
    if(live.origin==='https://weos.allukraft.com'&&request.method==='GET'&&upstream.status===200&&page&&/^text\/html(?:\s*;|$)/i.test(headers.get('content-type')||''))queueMarketing(ctx,env,'html_view',page,sourceChannel(live),'none');
    return new Response(request.method==='HEAD'?null:upstream.body,{status:upstream.status,headers});
  },
  async scheduled(_event,env,ctx) {ctx.waitUntil(pruneEnquiries(env).then(()=>retryEnquiryNotifications(env)));ctx.waitUntil(pruneMarketing(env));}
};
