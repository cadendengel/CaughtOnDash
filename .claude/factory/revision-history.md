# Revision history

## 2026-12-16 · FAC-169 · round 0
**Found:** overlapping feed loads could keep retrying or bring back the outage notice after a success, and a 200 with a non-JSON body was retried as an outage.
**Root cause:** loadFeed only cleared the timer on entry, so responses from superseded in-flight requests still changed state; one catch covered both fetch and res.json().
**Fix:** a request sequence ref makes loadFeed ignore superseded responses; only a rejected fetch schedules a retry, a json() failure shows the error card.
