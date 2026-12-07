/* "ARVEX is using the screen" (#1037): shown while ARVEX drives the real mouse or keyboard. ARVEX sends
   {type: "handover", on: true, reason, seconds} before it starts and {type: "handover", on: false} when it hands
   back. A countdown from `seconds`, then "in progress" until the card is taken away. Text only, never markup. */
(function (global) {
  "use strict";
  let card = null, timer = null;

  function hide() {
    clearInterval(timer);
    timer = null;
    if (card) card.remove();
    card = null;
  }

  function show(msg) {
    hide();
    if (!msg.on) return;
    card = document.createElement("div");
    card.id = "handover-card";
    Object.assign(card.style, {
      position: "fixed", top: "18px", left: "50%", transform: "translateX(-50%)", zIndex: "60",
      padding: "10px 18px", borderRadius: "14px", font: "15px system-ui, sans-serif", pointerEvents: "none",
      color: "#fff3df", background: "rgba(60,30,0,0.82)", border: "1px solid rgba(255,190,110,0.7)",
    });
    document.body.appendChild(card);
    let left = Math.max(0, Math.round(Number(msg.seconds) || 0));
    const reason = String(msg.reason || "a step").slice(0, 80);
    const draw = () => {
      card.textContent = left > 0
        ? `ARVEX needs the screen for ${reason}. Please stay away: ${left}`
        : `ARVEX is using the screen for ${reason}. If you move in, it asks before going on.`;
    };
    draw();
    timer = setInterval(() => { if (left > 0) { left -= 1; draw(); } }, 1000);
  }

  global.handoverCard = { show, hide };
})(window);
