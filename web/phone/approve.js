/* The iPhone app's confirm card and Face ID (#14).
 * The PC asks a question (`confirm`): the card shows the exact action, a countdown and Deny. Approve with Face ID
 * shows only when the PC added `webauthn` to the message (this phone has a passkey, the tier is Confirm and voice
 * lock is off); otherwise the card says to approve at the PC. Face ID is asked for straight from the tap, as Safari
 * needs. The PC checks the answer and closes every card with `confirm_done`; a late answer changes nothing.
 * "Set up Face ID on my phone" at the PC sends `passkey_setup`: the options are fetched at once so the tap can go
 * straight to Face ID. Everything from the PC is set with textContent. */
"use strict";

(function (root) {
  const AT_PC = "Approve that at the PC";
  const STRONG_AT_PC = "Say \"yes, do it\" at the PC";
  const CANCELLED = "Face ID was cancelled. Try again, deny, or answer at the PC.";
  const SETUP_CANCELLED = "Face ID was cancelled. Tap Set up Face ID to try again.";
  const CHECKING = "Checking Face ID…";
  const SETUP_DONE = "Face ID is set up for approvals.";
  const SETUP_FAILED = "Face ID setup didn't work. Ask ARVEX again at the PC.";
  const GRACE_S = 2;  // the card stays this long after its countdown, then closes even without confirm_done

  function encode(buffer) {
    const bytes = new Uint8Array(buffer);
    let text = "";
    for (const byte of bytes) text += String.fromCharCode(byte);
    return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function decode(text) {
    const b64 = String(text).replace(/-/g, "+").replace(/_/g, "/");
    const raw = atob(b64 + "===".slice((b64.length + 3) % 4));
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes.buffer;
  }

  /* deps: byId, send(msg), credentials (navigator.credentials or null), fetch, getToken, setInterval, clearInterval,
   *       setTimeout, clearTimeout, showError(text, calm) */
  function create(deps) {
    const $ = deps.byId;
    let open = null;      // the confirm message shown now
    let left = 0;
    let ticker = 0;
    let setupOptions = null;
    let setupTimer = 0;

    function note(text) { $("confirm-note").textContent = text; $("confirm-note").hidden = !text; }

    function stopTicker() { deps.clearInterval(ticker); ticker = 0; }

    function show(msg) {
      if (!msg || typeof msg.id !== "string") return;
      open = msg;
      const face = !!(msg.webauthn && deps.credentials && msg.tier === "confirm");
      $("confirm-action").textContent = String(msg.action || "");
      $("confirm-approve").hidden = !face;
      $("confirm-approve").disabled = false;
      $("confirm-deny").disabled = false;
      note(face ? "" : msg.tier === "strong" ? STRONG_AT_PC : AT_PC);
      left = Math.max(0, Math.round(Number(msg.seconds) || 10));
      $("confirm-left").textContent = `${left} s`;
      $("confirm-card").hidden = false;
      stopTicker();
      ticker = deps.setInterval(() => {
        left -= 1;
        $("confirm-left").textContent = `${Math.max(0, left)} s`;
        if (left <= -GRACE_S) close(msg.id);
      }, 1000);
    }

    function close(id) {
      if (!open || (id !== undefined && id !== open.id)) return;
      open = null;
      stopTicker();
      $("confirm-card").hidden = true;
      $("confirm-approve").hidden = true;
    }

    async function approve() {
      const msg = open;
      if (!msg || !msg.webauthn || !deps.credentials) return;
      const w = msg.webauthn;
      $("confirm-approve").disabled = true;
      let cred;
      try {
        cred = await deps.credentials.get({ publicKey: {
          challenge: decode(w.challenge), rpId: w.rp_id, userVerification: "required", timeout: 60000,
          allowCredentials: [{ type: "public-key", id: decode(w.cred_id) }],
        } });
      } catch {
        cred = null;
      }
      if (open !== msg) return;  // answered elsewhere meanwhile
      if (!cred) { $("confirm-approve").disabled = false; note(CANCELLED); return; }
      const r = cred.response;
      const sent = deps.send({ type: "confirm_approve", id: msg.id, assertion: {
        cred_id: encode(cred.rawId), client_data: encode(r.clientDataJSON),
        auth_data: encode(r.authenticatorData), signature: encode(r.signature),
      } });
      note(sent ? CHECKING : "Not connected to ARVEX. Answer at the PC.");
    }

    function deny() {
      if (!open) return;
      deps.send({ type: "confirm_deny", id: open.id });
      $("confirm-deny").disabled = true;
    }

    // ---- setting up Face ID ----
    function hideSetup() {
      deps.clearTimeout(setupTimer);
      setupTimer = 0;
      setupOptions = null;
      $("faceid-setup").hidden = true;
    }

    async function offerSetup(msg) {
      if (!deps.credentials) return;
      hideSetup();
      try {
        const response = await deps.fetch("/api/passkey/options", {
          method: "POST", cache: "no-store", headers: { Authorization: `Bearer ${deps.getToken()}` },
        });
        const body = await response.json();
        if (!response.ok || !body.ok) { deps.showError(body.error || SETUP_FAILED); return; }
        setupOptions = body.options;
      } catch {
        return;
      }
      $("faceid-setup").hidden = false;
      $("faceid-setup").disabled = false;
      setupTimer = deps.setTimeout(hideSetup, Math.max(1, Number(msg.seconds) || 120) * 1000);
    }

    async function setup() {
      const o = setupOptions;
      if (!o || !deps.credentials) return;
      $("faceid-setup").disabled = true;
      let cred;
      try {
        cred = await deps.credentials.create({ publicKey: {
          ...o, challenge: decode(o.challenge), user: { ...o.user, id: decode(o.user.id) },
        } });
      } catch {
        $("faceid-setup").disabled = false;
        deps.showError(SETUP_CANCELLED, true);
        return;
      }
      hideSetup();
      const r = cred.response;
      let ok = false;
      try {
        const response = await deps.fetch("/api/passkey/register", {
          method: "POST", cache: "no-store",
          headers: { Authorization: `Bearer ${deps.getToken()}`, "Content-Type": "application/json" },
          body: JSON.stringify({
            cred_id: encode(cred.rawId), client_data: encode(r.clientDataJSON),
            auth_data: encode(r.getAuthenticatorData()), spki: encode(r.getPublicKey()), alg: r.getPublicKeyAlgorithm(),
          }),
        });
        ok = response.ok && (await response.json()).ok === true;
      } catch {
        ok = false;
      }
      deps.showError(ok ? SETUP_DONE : SETUP_FAILED, ok);
    }

    $("confirm-approve").addEventListener("click", approve);
    $("confirm-deny").addEventListener("click", deny);
    $("faceid-setup").addEventListener("click", setup);

    return { show, close, offerSetup, isOpen: () => open !== null };
  }

  root.ArvexApprove = { create, encode, decode, AT_PC };
})(typeof window !== "undefined" ? window : globalThis);
