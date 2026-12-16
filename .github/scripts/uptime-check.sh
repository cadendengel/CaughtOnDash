#!/usr/bin/env bash
# Exits 0 if the health URL answers 200, 1 if it never does.
#
#   .github/scripts/uptime-check.sh http://127.0.0.1:8000/api/health/
#
# There is deliberately no default URL: running this by hand must not reach
# production by accident. The retries ride out a Render cold start, and can be
# tuned with UPTIME_ATTEMPTS, UPTIME_RETRY_DELAY and UPTIME_MAX_TIME (seconds).
set -uo pipefail

url="${1:-}"
if [ -z "$url" ]; then
  echo "usage: $0 <health-url>" >&2
  exit 2
fi

attempts="${UPTIME_ATTEMPTS:-3}"
delay="${UPTIME_RETRY_DELAY:-20}"
max_time="${UPTIME_MAX_TIME:-60}"
code=000
body=''

for ((attempt = 1; attempt <= attempts; attempt++)); do
  # With no response curl still writes the status line, as 000.
  response=$(curl -sS --max-time "$max_time" -w '\n%{http_code}' "$url")
  code="${response##*$'\n'}"
  body="${response%$'\n'*}"

  if [ "$code" = "200" ]; then
    echo "ok    ${code} ${body}"
    exit 0
  fi

  echo "attempt ${attempt}/${attempts}: ${code}"
  if [ "$attempt" -lt "$attempts" ]; then
    sleep "$delay"
  fi
done

# A 503 body says what is wrong, so print it along with the status.
echo "FAIL  ${code} ${body}"
exit 1
