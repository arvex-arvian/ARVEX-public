/* The wall touchscreen's calibration screen (#2166), from the backend's `wall` message (arvex/wall_mode.py):
 * {state: "corner", corner: "top-left", n: 1} shows a target in that corner of this screen and "Pinch on the top-left
 * corner (1 of 4)", with the `message` line above it when a bad calibration started again; "ready" says touch is on
 * and fades; "off" hides it.
 * Text goes in with textContent only. It draws nothing until the first message, and needs no camera. */
(function () {
  "use strict";

  const SPOTS = { "top-left": [0, 0], "top-right": [1, 0], "bottom-right": [1, 1], "bottom-left": [0, 1] };
  const READY_MS = 2500;
  let card = null;
  let target = null;
  let text = null;
  let timer = 0;

  function build(doc) {
    card = doc.createElement("div");
    card.className = "wall-card";
    Object.assign(card.style, { position: "fixed", inset: "0", zIndex: "60", background: "rgba(4,10,24,0.72)",
                                display: "none", pointerEvents: "none" });
    target = doc.createElement("div");
    Object.assign(target.style, { position: "absolute", width: "72px", height: "72px", borderRadius: "50%",
                                  border: "6px solid #4aa3ff", boxShadow: "0 0 24px #4aa3ff" });
    text = doc.createElement("p");
    Object.assign(text.style, { position: "absolute", left: "0", right: "0", top: "45%", margin: "0",
                                textAlign: "center", font: "600 28px system-ui, sans-serif", color: "#e8eefc",
                                whiteSpace: "pre-line" });
    card.append(target, text);
    doc.body.append(card);
  }

  function place(corner) {
    const spot = SPOTS[corner];
    target.style.display = spot ? "block" : "none";
    if (!spot) return;
    target.style.left = spot[0] ? "" : "12px";
    target.style.right = spot[0] ? "12px" : "";
    target.style.top = spot[1] ? "" : "12px";
    target.style.bottom = spot[1] ? "12px" : "";
  }

  function show(msg, doc = document) {
    if (!msg || typeof msg !== "object") return false;
    if (!card) build(doc);
    clearTimeout(timer);
    const state = msg.state;
    if (state === "off") {
      card.style.display = "none";
      return true;
    }
    card.style.display = "block";
    if (state === "corner" && Object.prototype.hasOwnProperty.call(SPOTS, msg.corner)) {
      const n = Number.isInteger(msg.n) ? msg.n : 1;
      const why = typeof msg.message === "string" && msg.message ? `${msg.message.slice(0, 160)}\n` : "";
      place(msg.corner);
      text.textContent = `${why}Pinch on the ${msg.corner.replace("-", " ")} corner (${n} of 4)`;
    } else if (state === "ready") {
      place(null);
      text.textContent = "Wall touch is on: pinch to click";
      timer = setTimeout(() => { card.style.display = "none"; }, READY_MS);
    } else {
      card.style.display = "none";
      return false;
    }
    return true;
  }

  window.ArvexWallCard = { show, state: () => (card ? { shown: card.style.display !== "none", text: text.textContent } : null) };
})();
