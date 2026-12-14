"""The public lock screen contains no quote/customer data before verification."""
from html import escape
from urllib.parse import quote


def render_login(ref: str, *, delegate: bool = False) -> str:
    back_suffix = "delegate" if delegate else "customer-panel"
    endpoint = escape("/api/public/quote/" + quote(ref, safe=""), quote=True)
    back = escape("/q/" + quote(ref, safe="") + "/" + back_suffix, quote=True)
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Verify to open your quote • CutList</title>
<style>
body{font:16px system-ui;background:#f5f2eb;color:#202521;padding:1rem}
main{max-width:28rem;margin:2rem auto;padding:1.4rem;border:1px solid #dadbd2;border-radius:14px;background:white}
label{display:block;margin:.8rem 0}input,button{font:inherit;padding:.6rem .8rem;border-radius:8px;border:1px solid #c6ccc5}
input{display:block;width:100%;box-sizing:border-box;margin-top:.25rem}
button{background:#0a5a48;color:white;cursor:pointer}button:disabled{opacity:.55}
</style>""" + f"""
<main data-endpoint="{endpoint}" data-return="{back}" data-role="{int(delegate)}">
<h1>{"Sign in as authorized contact" if delegate else "Open your quote"}</h1>
<p>Verify once to view the quote and manage your order.</p>
{"" if delegate else f'<p><a href="/q/{quote(ref,safe="")}/delegate">Sign in as authorized contact</a></p>'}
<form id="request">
<label>Last 6 digits of your registered mobile
<input name="last6" inputmode="numeric" autocomplete="off" pattern="[0-9]{{6}}" maxlength="6" required></label>
<button type="submit">Send email code</button>
</form>
<form id="verify" hidden>
<label>Code sent to your registered email
<input name="otp" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{{6}}" maxlength="6" required></label>
<button type="submit">Verify and open quote</button>
</form>
<p id="message" role="status" aria-live="polite"></p>
<p>No email on this quote? Ask your vendor to update your contact details.</p>
</main>
""" + """
<script>
'use strict';
const root = document.querySelector('main'), first = document.getElementById('request'),
      second = document.getElementById('verify'), message = document.getElementById('message');
let confirmedMobile = '';
async function post(path, body, form) {
  const button = form.querySelector('button'); button.disabled = true;
  try {
    const response = await fetch(root.dataset.endpoint + path, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Please check your details.');
    return payload;
  } catch(error) {
    message.textContent = error.message || 'Please try again.';
    return null;
  } finally { button.disabled = false; }
}
first.onsubmit = async event => {
  event.preventDefault(); message.textContent = 'Sending…';
  const digits = first.elements.last6.value.trim();
  const result = await post((root.dataset.role === '1' ? '/delegate-code' : '/session-code'),{verifyLast6:digits},first);
  if (!result) return;
  confirmedMobile = digits; second.hidden = false;
  message.textContent = 'Code sent to the saved customer email.';
  second.elements.otp.focus();
};
second.onsubmit = async event => {
  event.preventDefault(); message.textContent = 'Checking…';
  const result = await post((root.dataset.role === '1' ? '/delegate-session' : '/customer-session'),{
    verifyLast6:confirmedMobile, otp:second.elements.otp.value.trim()
  },second);
  if (result) location.assign(root.dataset.return);
};
</script></html>
"""
