"""The browser session's time limits, spoken lines and page-read script (#893), moved out of `session.py` (#1736)."""

from __future__ import annotations

ACTION_TIMEOUT_MS = 5000  # one fill, select or click
NAV_TIMEOUT_MS = 15000  # one page load (domcontentloaded)
NEW_WINDOW_TIMEOUT = 10.0  # seconds for a second or third window to appear in the background
STOP_TIMEOUT = 1.0  # seconds for window.stop() after an abort
MAX_TEXT = 20000  # characters of page text read back; the tool cuts further

NO_CHROME = "I can't find Chrome on this PC, so my browser is out of action. Everything else still works."
NO_PLAYWRIGHT = "My browser tools aren't installed on this PC yet, so I can't do that."
NO_WINDOW = "My browser window didn't come back, so I've left it."
OFF_LIST = ("That page took me to a site that isn't on my list, so I've stopped there. "
            "Ask me to open a site to carry on.")
NOTHING_OPEN = "My browser has no site open yet. Ask me to open one first."
SLOW = "{site} is taking too long to load, so I've left the window as it is."
POPUP = "The page opened a second window. I only work in the first one, so that one's yours."

# Collects the visible fields and buttons in one call, tagging each with data-arvex-ref so the
# session can find exactly that element again. Old tags are cleared first. Reads only; changes nothing else.
READ_JS = r"""() => {
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const seen = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-arvex-ref]').forEach(e => e.removeAttribute('data-arvex-ref'));
  let n = 0;
  const tag = el => { n += 1; el.setAttribute('data-arvex-ref', String(n)); return String(n); };
  const labelOf = el => {
    if (el.labels && el.labels.length) return clean(el.labels[0].innerText);
    const by = el.getAttribute('aria-labelledby');
    if (by) return clean(by.split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' '));
    return '';
  };
  const fields = [];
  document.querySelectorAll('input, select, textarea').forEach(el => {
    const type = (el.tagName === 'INPUT' ? (el.getAttribute('type') || 'text') : el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'file'].includes(type) || el.disabled || !seen(el)) return;
    fields.push({ref: tag(el), label: labelOf(el), kind: type, autocomplete: el.getAttribute('autocomplete') || '',
      name: el.getAttribute('name') || '', id: el.id || '', placeholder: el.getAttribute('placeholder') || '',
      aria_label: el.getAttribute('aria-label') || '',
      options: el.tagName === 'SELECT' ? Array.from(el.options).map(o => clean(o.label || o.text)) : []});
  });
  const buttons = [];
  document.querySelectorAll('button, input[type=submit], input[type=button], [role=button]').forEach(el => {
    if (el.disabled || !seen(el)) return;
    const name = clean(el.getAttribute('aria-label') || el.innerText || el.value || '');
    if (name) buttons.push({ref: tag(el), name: name});
  });
  const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src || '');
  return {text: (document.body ? document.body.innerText : '').slice(0, MAX_TEXT), fields, buttons, frames};
}""".replace("MAX_TEXT", str(MAX_TEXT))
