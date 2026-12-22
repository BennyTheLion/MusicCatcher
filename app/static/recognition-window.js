"use strict";
// Independent, finalized audio clips work with WebM and MP4 MediaRecorder.
// The deadline covers recording plus network recognition, starting when the
// microphone is ready. Only the first in-time match can win.
function recognizeWithin({stream, request, onTick = () => {}, onSample = () => {},
  durationMs = 30000, clipMs = 8000}) {
  return new Promise((resolve, reject) => {
    const deadline = performance.now() + durationMs;
    let settled = false, recorder = null, clipTimer = null, ticker = null, deadlineTimer = null;
    let completed = 0, errors = 0, pending = 0;
    const controller = new AbortController();
    function finish(track, error) {
      if (settled) return;
      settled = true;
      clearTimeout(clipTimer);
      clearTimeout(deadlineTimer);
      clearInterval(ticker);
      controller.abort();
      if (recorder && recorder.state !== "inactive") {
        try { recorder.stop(); } catch (_) {}
      }
      stream.getTracks().forEach(track => track.stop());
      if (error) reject(error);
      else resolve(track);
    }
    function timedOut() {
      finish({matched: false, timedOut: true, completed, errors, pending});
    }
    function tick() {
      const remaining = deadline - performance.now();
      if (remaining <= 0) { timedOut(); return; }
      onTick(Math.ceil(remaining / 1000), pending, recorder !== null);
    }
    function capture() {
      if (settled) return;
      const remaining = deadline - performance.now();
      // Leave enough time to submit a usable clip and receive a response.
      if (remaining < clipMs + 1000) {
        recorder = null;
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      const current = new MediaRecorder(stream, {audioBitsPerSecond: 128000});
      recorder = current;
      const chunks = [];
      current.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      current.onerror = e => finish(null, e.error || Error("Recording failed"));
      current.onstop = () => {
        if (settled) return;
        if (performance.now() >= deadline) { timedOut(); return; }
        const blob = new Blob(chunks, {type: current.mimeType});
        try {
          // Keep the next capture running while the prior clip is identified.
          capture();
          if (blob.size) {
            onSample(blob);
            pending++;
            const remainingMs = deadline - performance.now();
            Promise.resolve().then(() => request(blob, controller.signal, remainingMs))
              .then(track => {
                if (settled) return;
                completed++;
                if (performance.now() >= deadline) { timedOut(); return; }
                if (track?.matched) finish(track);
              })
              .catch(() => { if (!settled) errors++; })
              .finally(() => { pending--; });
          }
        } catch (error) { finish(null, error); }
      };
      current.start();
      clipTimer = setTimeout(() => {
        if (!settled && current.state !== "inactive") current.stop();
      }, clipMs);
    }
    deadlineTimer = setTimeout(timedOut, durationMs);
    ticker = setInterval(tick, 200);
    try { tick(); capture(); } catch (error) { finish(null, error); }
  });
}
