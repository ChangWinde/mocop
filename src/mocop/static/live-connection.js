// Keeps one event stream open while the dashboard wants live data, extracted
// from app.js under the ADR-0021 leaf pattern. The service counts an open
// stream as a viewer and samples faster for it, so a page that nobody sees
// gives its stream up. Showing the page opens a new one, whose first frame is
// the full current snapshot. No DOM and no dashboard state: the caller decides
// what is wanted, reads the stream, and handles a lost one.
(() => {
  "use strict";

  // Delay before the next connect after consecutive failed reads: 1.2 s,
  // doubling to a 30 s ceiling, so a client refused with 503 at the stream
  // limit stops retrying every 1.2 s while the service stays reachable.
  function reconnectDelayMs(failures) {
    return Math.min(30_000, 1_200 * 2 ** Math.max(0, Math.min(failures, 16) - 1));
  }

  function create({
    active,
    wanted,
    read,
    onLost,
    backoffMs,
    schedule = globalThis.setTimeout,
    cancel = globalThis.clearTimeout,
  }) {
    let running = false;
    let stream = null;
    let wake = null;

    // Rest for the delay, or without one until refresh().
    async function rest(delayMs = null) {
      let timer = null;
      await new Promise((resolve) => {
        wake = resolve;
        if (delayMs != null) timer = schedule(resolve, delayMs);
      });
      wake = null;
      if (timer != null) cancel(timer);
    }

    async function run() {
      let failures = 0;
      while (active()) {
        if (!wanted()) {
          await rest();
          continue;
        }
        stream = new AbortController();
        const { signal } = stream;
        try {
          await read({ signal, onOpen: () => { failures = 0; } });
        } catch (_error) {
          // A stream given up on purpose is not a lost one.
          if (signal.aborted) continue;
          failures += 1;
          await onLost();
        } finally {
          stream = null;
        }
        if (active()) await rest(Math.max(reconnectDelayMs(failures), backoffMs()));
      }
    }

    return Object.freeze({
      // Returns whether this call started the loop.
      start() {
        if (running) return false;
        running = true;
        run().finally(() => { running = false; });
        return true;
      },
      // Call after the answer of active() or wanted() may have changed: gives
      // an unwanted stream up and ends a rest, so the loop looks again.
      refresh() {
        if (!active() || !wanted()) stream?.abort();
        wake?.();
      },
    });
  }

  globalThis.MocopLiveConnection = Object.freeze({ create, reconnectDelayMs });
})();
