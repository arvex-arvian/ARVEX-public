/* The voice enrolment card's plain parts (#255; moved out of enrol.js, #1780): the view model for each `enrol`
   message, what the card shows for it, the meter maths and the file checks, plus the WAV drop. No DOM here except
   the drop, so a test can run it in node without a browser. web/enrol.js builds the card on top. */
(function () {
  "use strict";

  const ENROL = { attackMs: 50, releaseMs: 250, nextDelayMs: 900, doneDelayMs: 2500, doneFallbackMs: 12000, segments: 24 };
  const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
  const RESULTS = {
    great: { text: "Great", kind: "good" },
    too_quiet: { text: "Too quiet: a little louder", kind: "retry" },
    too_noisy: { text: "Too much background noise", kind: "retry" },
    too_short: { text: "Too short: read the whole line", kind: "retry" },
  };
  const VERDICTS = { strong: { text: "Strong", bars: 3 }, ok: { text: "OK", bars: 2 }, weak: { text: "Weak", bars: 1 } };
  const ADVICE = "Still not right? Try a quieter room, or closer to the microphone.";
  const TEST_SENTENCE = "Say: Hello ARVEX";

  const count = (value, fallback) => (Number.isFinite(Number(value)) ? Math.max(0, Math.floor(Number(value))) : fallback);

  /** The next view model for an `enrol` message (null: the screen is closed). Unknown words are ignored. */
  function reduce(prev, msg) {
    const base = prev || { phase: "step", n: 1, total: 6, sentence: "", doneDots: 0 };
    switch (msg.phase) {
      case "closed":
        return null;
      case "done":
        return { ...base, phase: "done", recording: false };
      case "step": {
        const n = count(msg.n, 1);
        return { phase: "step", n, total: count(msg.total, 6), sentence: String(msg.sentence || ""), doneDots: n - 1,
                 recording: false, result: null, advice: false, verdict: null };
      }
      case "recording":
        return { ...base, recording: true, result: null, advice: false };
      case "result": {
        const result = msg.result in RESULTS ? msg.result : null;
        if (!result) return base;
        const doneDots = !msg.upload && result === "great" ? count(msg.n, base.n) : base.doneDots;
        return { ...base, recording: false, result, advice: !!msg.advice, upload: !!msg.upload, doneDots };
      }
      case "saving":
        return { ...base, phase: "saving", recording: false, result: null, doneDots: base.total };
      case "test":
        return { ...base, phase: "test", recording: false, sentence: TEST_SENTENCE, result: null,
                 retry: !!msg.retry, doneDots: base.total };
      case "verdict":
        return { ...base, phase: "verdict", recording: false, verdict: msg.verdict in VERDICTS ? msg.verdict : "weak",
                 final: !!msg.final };
      case "unavailable":
      case "error":
        return { phase: msg.phase, message: String(msg.message || ""), recording: false };
      default:
        return base;
    }
  }

  /** What the card shows for a view model; `state` is the face state ("listening" while recording). */
  function describe(model, state) {
    if (!model) return null;
    const cancel = { action: "cancel", label: "Cancel" };
    const view = { progress: "", sentence: model.sentence || "", rec: false, meter: false, result: "", kind: "",
                   bars: 0, buttons: [], hint: "", dots: 0, total: model.total || 0, checking: false,
                   showMeter: model.phase === "step" || model.phase === "test" };
    if (model.phase === "unavailable" || model.phase === "error") {
      return { ...view, sentence: model.message, dots: 0, total: 0, buttons: [{ action: "close", label: "Close", primary: true }] };
    }
    view.dots = model.doneDots || 0;
    if (model.phase === "step") view.progress = `Step ${model.n} of ${model.total}`;
    if (model.phase === "test") view.progress = "Test";
    if (model.phase === "saving") {
      return { ...view, progress: "Almost done", sentence: "", result: "Saving your voiceprint", buttons: [] };
    }
    if (model.phase === "verdict") {
      const verdict = VERDICTS[model.verdict];
      const buttons = model.verdict === "weak" && !model.final
        ? [{ action: "more", label: "Record 3 more", primary: true }, { action: "cancel", label: "Close" }]
        : [{ action: "close", label: "Close", primary: true }];
      return { ...view, progress: "Your voice", sentence: "", result: verdict.text, kind: `verdict-${model.verdict}`,
               bars: verdict.bars, buttons, dots: model.total, hint: model.final && model.verdict === "weak" ? ADVICE : "" };
    }
    if (model.phase === "done") return { ...view, progress: "Your voice", dots: model.total, buttons: [] };
    if (model.recording) {
      const live = state !== "thinking";  // the backend shows thinking while it checks the clip
      return { ...view, rec: live, meter: live, checking: !live, result: live ? "" : "Checking",
               buttons: [{ action: "record", label: live ? "Recording…" : "Checking…", primary: true, disabled: true }, cancel] };
    }
    const failed = model.result && RESULTS[model.result].kind === "retry";
    if (model.result) {
      view.result = RESULTS[model.result].text;
      view.kind = RESULTS[model.result].kind;
    } else if (model.retry) {
      view.result = "Too short: say Hello ARVEX again";
      view.kind = "retry";
    }
    if (failed && model.advice) view.hint = ADVICE;
    view.buttons = failed || model.retry
      ? [{ action: "redo", label: "Redo", primary: true }, cancel]
      : [{ action: "record", label: "Record", primary: true }, cancel];
    if (!view.hint) view.hint = "Say ready to start" + (model.phase === "step" ? " · or drop a WAV file here" : "");
    return view;
  }

  /** The meter level after `dtMs`: quick to rise, slower to fall. */
  function smooth(current, target, dtMs, attackMs, releaseMs) {
    const rate = target > current ? attackMs : releaseMs;
    return current + (target - current) * Math.min(1, dtMs / Math.max(1, rate));
  }

  /** How many of `segments` light at `level` (0 to 1). */
  function litSegments(level, segments) {
    return Math.max(0, Math.min(segments, Math.round(Math.max(0, Math.min(1, Number(level) || 0)) * segments)));
  }

  /** Why a dropped file is refused before it is sent, or "" if it may go. */
  function refuseFile(file) {
    if (!file || !/\.wav$/i.test(file.name || "")) return "That isn't a WAV file. Please drop a .wav recording.";
    if (file.size > MAX_UPLOAD_BYTES) return "That file is over 50 MB. Please use a shorter recording.";
    return "";
  }

  /** A WAV dropped on the card goes to the local server with fetch (POST /api/voice/enrol). */
  function dropUpload(root, deps) {
    async function upload(file) {
      const refused = refuseFile(file);
      if (refused) { deps.showError(refused); return; }
      try {
        const res = await fetch("/api/voice/enrol", { method: "POST", body: file,
                                                      headers: { "X-ARVEX": "1", "Content-Type": "audio/wav" } });
        if (!res.ok) deps.showError((await res.text()) || "I couldn't use that recording.");
      } catch (err) {
        deps.showError("I couldn't send that recording.");
      }
    }

    root.addEventListener("dragover", (e) => { e.preventDefault(); root.classList.add("dropping"); });
    root.addEventListener("dragleave", () => root.classList.remove("dropping"));
    root.addEventListener("drop", (e) => {
      e.preventDefault();
      root.classList.remove("dropping");
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) upload(file);
    });
    window.addEventListener("dragover", (e) => e.preventDefault());  // a missed drop must not open the file
    window.addEventListener("drop", (e) => e.preventDefault());
  }

  const api = { reduce, describe, smooth, litSegments, refuseFile, dropUpload, ENROL };
  if (typeof window !== "undefined") window.ArvexEnrolModel = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;  // node, for the tests
})();
