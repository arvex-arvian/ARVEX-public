/* Phone-side events for ARVEX's log (issue #1099): a clip started, ended or was cut off (and why), the socket
 * came back after a drop, the mic was refused, iOS took the sound for a call or Siri, the page was hidden.
 * Each one is a name, a short reason from a fixed list and the phone's time. Never speech, text or a token.
 * While the link is down they wait here, in memory only, at most MAX_QUEUE (the oldest go first). */
"use strict";

(function (root) {
  const MAX_QUEUE = 50;
  const MAX_REASON = 40;

  /* deps: send(msg) -> true when it went out on a live link, now() -> ms */
  function create(deps) {
    const queue = [];

    function flush() {
      while (queue.length) {
        const item = queue[0];
        if (!deps.send({ type: "phone_event", ...item, age_ms: Math.max(0, deps.now() - item.at) })) return false;
        queue.shift();
      }
      return true;
    }

    function record(event, extra = {}) {
      const item = { event, at: deps.now() };
      if (typeof extra.reason === "string" && extra.reason) item.reason = extra.reason.slice(0, MAX_REASON);
      if (Number.isInteger(extra.code)) item.code = extra.code;
      if (Number.isFinite(extra.offline_s)) item.offline_s = Math.round(extra.offline_s * 10) / 10;
      for (const key of ["total_ms", "reply_ms"]) {  // voice_latency (#1970): numbers only
        if (Number.isFinite(extra[key])) item[key] = Math.round(extra[key]);
      }
      queue.push(item);
      while (queue.length > MAX_QUEUE) queue.shift();
      flush();
    }

    return {
      record,
      flush,
      clear() { queue.length = 0; },  // unpaired: nothing outlives the pairing
      size: () => queue.length,
    };
  }

  root.ArvexPhoneEvents = { create, MAX_QUEUE };
})(typeof window !== "undefined" ? window : globalThis);
