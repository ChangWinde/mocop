# ADR-0037: Pace and compress the event stream

Status: Accepted

Date: 2026-12-13

## Context

`GET /api/events` sends the whole snapshot for every state revision. Hosts report
on their own schedules, so revisions follow one another within a second on most
fleets. A 128-second recording of one deployment with eight monitored hosts held
162 revisions of 30.6 KB on average, which is 2,266 KB per minute for each open
dashboard. Dashboards are often read through an SSH tunnel or a relay, where that
traffic competes with other sessions.

## Decision

Keep the event format and reduce its cost in two places:

- Send at most one snapshot per second to each client. The first revision after a
  quiet second goes out at once; the revisions that follow within a second share
  one frame, which carries the latest state.
- Compress the stream with gzip when the request's `Accept-Encoding` names it
  with a nonzero weight. The whole response is one gzip stream that is flushed
  after every frame, so a frame arrives whole and refers to the previous one
  instead of repeating it. Other clients receive plain text as before.

## Alternatives

All figures replay the same recording.

| Option | KB per minute | Ratio |
|---|---|---|
| Every revision, plain (before) | 2,266 | 1 |
| At most one per second, plain | 518 | 4.4 |
| Only changed hosts, plain | 450 | 5 |
| Every revision, gzip | 34 | 66 |
| Only changed hosts, gzip | 31 | 73 |
| At most one per second, gzip (chosen) | 13 | 174 |

- Sending only the changed hosts needs a second event type, merge and resync logic
  in every client, and a full frame after every gap, and gains less than the
  chosen option.
- A longer interval saves little after compression and makes the dashboard later
  than `pollIntervalSeconds` allows on short cadences.
- Compressing each frame alone loses the reference to the previous frame: the
  first frame of the recording takes 4.7 KB, the later ones 0.4 KB on average.

## Impact

No configuration, schema, or event change. Every frame is still the exact
`GET /api/snapshot` object, and a client must already tolerate skipped revisions.
A snapshot reaches a client at most one second later than before. Compressing a
frame took 0.09 ms at the median on an AMD Ryzen 9 9950X, and each of the at most
16 streams holds one compressor of about 256 KB.

Compression can reveal a secret that shares a stream with text an attacker
chooses. The snapshot contains no capability or token, so nothing in the stream
is such a secret.
