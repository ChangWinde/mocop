import assert from "node:assert/strict";

await import("../src/mocop/static/live-connection.js");

const { create, reconnectDelayMs } = globalThis.MocopLiveConnection;
const settle = () => new Promise((resolve) => setImmediate(resolve));

// A dashboard whose visibility, stream, and timers the test controls.
function dashboard({ wanted = true } = {}) {
  const page = { active: true, wanted, streams: [], losses: 0, backoffMs: 0, timers: new Map() };
  let nextTimer = 1;
  page.connection = create({
    active: () => page.active,
    wanted: () => page.wanted,
    read: ({ signal, onOpen }) => new Promise((resolve, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason));
      page.streams.push({ signal, open: onOpen, end: resolve, fail: () => reject(new Error("lost")) });
    }),
    onLost: async () => { page.losses += 1; },
    backoffMs: () => page.backoffMs,
    schedule: (callback, delayMs) => {
      page.timers.set(nextTimer, { callback, delayMs });
      return nextTimer++;
    },
    cancel: (id) => page.timers.delete(id),
  });
  page.show = (visible) => {
    page.wanted = visible;
    page.connection.refresh();
    return settle();
  };
  page.delays = () => [...page.timers.values()].map((timer) => timer.delayMs);
  page.elapse = () => {
    const [[id, timer]] = page.timers;
    page.timers.delete(id);
    timer.callback();
    return settle();
  };
  return page;
}

{
  // Hiding the page closes the stream without treating it as a failure, and
  // nothing is requested until it is shown; then a new stream opens at once.
  const page = dashboard();
  assert.equal(page.connection.start(), true);
  page.streams[0].open();
  await page.show(false);
  assert.equal(page.streams[0].signal.aborted, true);
  await page.show(false);
  assert.deepEqual([page.streams.length, page.losses, page.delays()], [1, 0, []]);
  await page.show(true);
  assert.equal(page.streams.length, 2);
  assert.equal(page.streams[1].signal.aborted, false);
  // Showing a page that is already connected keeps its stream.
  await page.show(true);
  assert.equal(page.streams.length, 2);
}

{
  // A flicker that ends before the loop runs again still yields one stream.
  const page = dashboard();
  page.connection.start();
  page.wanted = false;
  page.connection.refresh();
  await page.show(true);
  assert.equal(page.streams.length, 2);
  assert.deepEqual([page.streams[0].signal.aborted, page.streams[1].signal.aborted], [true, false]);
  assert.equal(page.losses, 0);
}

{
  // A page opened in a background tab waits for its first look.
  const page = dashboard({ wanted: false });
  page.connection.start();
  await settle();
  assert.equal(page.streams.length, 0);
  await page.show(true);
  assert.equal(page.streams.length, 1);
}

{
  // Lost streams back off, an opened one resets the count, and the caller's
  // own backoff is the floor. Showing the page skips what is left of a delay.
  const page = dashboard();
  page.connection.start();
  page.streams[0].fail();
  await settle();
  assert.deepEqual([page.losses, page.delays()], [1, [1_200]]);
  await page.elapse();
  page.streams[1].fail();
  await settle();
  assert.deepEqual([page.losses, page.delays()], [2, [2_400]]);
  await page.show(true);
  assert.deepEqual([page.streams.length, page.delays()], [3, []]);
  page.streams[2].open();
  page.backoffMs = 8_000;
  page.streams[2].fail();
  await settle();
  assert.deepEqual([page.losses, page.delays()], [3, [8_000]]);
}

{
  // A server that ends the stream is asked again after the shortest delay.
  const page = dashboard();
  page.connection.start();
  page.streams[0].end();
  await settle();
  assert.deepEqual([page.losses, page.delays()], [0, [1_200]]);
}

{
  // One loop at a time; after the dashboard stopped (its token was refused),
  // a later start opens a stream again.
  const page = dashboard();
  page.connection.start();
  assert.equal(page.connection.start(), false);
  page.active = false;
  page.connection.refresh();
  await settle();
  assert.equal(page.streams[0].signal.aborted, true);
  assert.deepEqual([page.losses, page.delays()], [0, []]);
  page.active = true;
  assert.equal(page.connection.start(), true);
  assert.equal(page.streams.length, 2);
  // The same holds when it stops between two attempts.
  page.streams[1].fail();
  await settle();
  page.active = false;
  page.connection.refresh();
  await settle();
  assert.deepEqual(page.delays(), []);
  page.active = true;
  assert.equal(page.connection.start(), true);
  assert.equal(page.streams.length, 3);
}

{
  // A refused or failed stream backs off to 30 s; a stream that ended
  // normally (no failure) reconnects after the 1.2 s floor.
  assert.deepEqual(
    [0, 1, 2, 3, 4, 5, 6, 7, 1_000].map(reconnectDelayMs),
    [1_200, 1_200, 2_400, 4_800, 9_600, 19_200, 30_000, 30_000, 30_000],
  );
}

console.log("live-connection tests passed");
