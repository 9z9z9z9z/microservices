#!/usr/bin/env sh
set -eu

BASE_URL=${BASE_URL:-https://alerts.lab.local}
REQUEST_PATH=${REQUEST_PATH:-/api/v1/notices/alert-001}
REQUESTS=${REQUESTS:-120}
PARALLELISM=${PARALLELISM:-6}

case "$REQUESTS:$PARALLELISM" in
  *[!0-9:]*|0:*|*:0)
    echo "REQUESTS and PARALLELISM must be positive integers" >&2
    exit 2
    ;;
esac

RESULTS=$(mktemp)
trap 'rm -f "$RESULTS"' EXIT HUP INT TERM

START_NS=$(date +%s%N)
seq 1 "$REQUESTS" | xargs -P "$PARALLELISM" -I{} sh -c '
  curl --silent --show-error --insecure \
    -H "X-Request-ID: lab6-{}" \
    -o /dev/null \
    -w "%{http_code} %{time_total}\n" \
    "$1$2"
' sh "$BASE_URL" "$REQUEST_PATH" > "$RESULTS"
END_NS=$(date +%s%N)

echo "HTTP status counts:"
awk '{count[$1]++} END {for (code in count) printf "  %s %d\n", code, count[code]}' "$RESULTS" | sort

P95_RANK=$(( (REQUESTS * 95 + 99) / 100 ))
P95_SECONDS=$(sort -k2,2n "$RESULTS" | sed -n "${P95_RANK}p" | awk '{print $2}')
ELAPSED_SECONDS=$(awk -v start="$START_NS" -v end="$END_NS" 'BEGIN {printf "%.3f", (end-start)/1000000000}')
RPS=$(awk -v n="$REQUESTS" -v elapsed="$ELAPSED_SECONDS" 'BEGIN {if (elapsed > 0) printf "%.2f", n/elapsed; else print "n/a"}')

printf 'Requests: %s\nConcurrency: %s\nWall time: %s s\nApprox. RPS: %s\nClient p95: %s s\n' \
  "$REQUESTS" "$PARALLELISM" "$ELAPSED_SECONDS" "$RPS" "$P95_SECONDS"
echo "Use Prometheus/Grafana p95 and 5xx panels for the report; client timings are supporting evidence."
