# Revision history

## 2026-12-16 · FAC-169 · round 0
**Found:** in a real browser the feed could not read the backend's Retry-After on a cross-origin 503, so it ignored the server's 10 s wait and used its own 2/4/8 s backoff.
**Root cause:** the frontend and backend are on different origins, and settings.py set no CORS_EXPOSE_HEADERS, so the browser hid Retry-After; Vitest mocks pass headers straight through, so the tests could not catch it.
**Fix:** CORS_EXPOSE_HEADERS = ['Retry-After'] in settings.py, plus a backend test that checks Access-Control-Expose-Headers on a cross-origin 503.

## 2026-12-16 · FAC-169 · round 0
**Found:** overlapping feed loads could keep retrying or bring back the outage notice after a success, and a 200 with a non-JSON body was retried as an outage.
**Root cause:** loadFeed only cleared the timer on entry, so responses from superseded in-flight requests still changed state; one catch covered both fetch and res.json().
**Fix:** a request sequence ref makes loadFeed ignore superseded responses; only a rejected fetch schedules a retry, a json() failure shows the error card.
