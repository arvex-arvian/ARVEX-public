/* Which brain answered, and an offline badge (#40). ARVEX sends {type: "brain", who, offline} after each reply:
   who is "claude", "local" or "backup"; offline is true while Claude can't be reached and the local brain answers.
   A small corner label, never over the face; built-in commands send nothing, so the last brain's label stays. */
(function (global) {
  "use strict";
  const NAMES = { claude: "Claude", local: "Local brain", backup: "Backup brain" };
  let badge = null;

  function element() {
    if (badge) return badge;
    badge = document.createElement("div");
    badge.id = "brain-badge";
    Object.assign(badge.style, {
      position: "fixed", right: "16px", bottom: "12px", zIndex: "20", font: "12px system-ui, sans-serif",
      letterSpacing: "0.06em", padding: "3px 9px", borderRadius: "999px", pointerEvents: "none",
      color: "rgba(190,225,255,0.85)", border: "1px solid rgba(120,200,255,0.35)", background: "rgba(10,20,40,0.45)",
    });
    document.body.appendChild(badge);
    return badge;
  }

  function show(msg) {
    const name = NAMES[msg.who];
    if (!name) return;
    const el = element();
    el.textContent = msg.offline ? `${name} · offline` : name;
    el.dataset.offline = msg.offline ? "yes" : "no";
    el.style.color = msg.offline ? "rgba(255,210,140,0.95)" : "rgba(190,225,255,0.85)";
    el.style.borderColor = msg.offline ? "rgba(255,190,110,0.6)" : "rgba(120,200,255,0.35)";
  }

  global.brainBadge = { show, NAMES };
})(window);
