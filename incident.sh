#!/usr/bin/env bash
# incident.sh — runs the app in the "after all exercises" state with the flaws RESTORED.
# You diagnose through Grafana (Tempo / Prometheus) and /diag — do NOT read the code in .run/incident-*.
#
#   ./incident.sh start final            # the final (ex. 18): several flaws at once
#   ./incident.sh start final-b          # the transfer task of ex. 18: one flaw you have not seen in this form
#   ./incident.sh start mini-II          # mini-incidents after the blocks: mini-I … mini-IV
#   ./incident.sh start reference        # the healthy state after ex. 17, the same configuration of the test
#   ./incident.sh start custom 12 F7     # any state: --after 12 with F7 restored
#   ./incident.sh traffic [name]         # incident traffic (k6, ~4 min) → results/<name>.json, <name>-run.json
#   DURATION=60s ./incident.sh traffic x # a shorter run (final-b)
#   ./incident.sh stop                   # stops the incident app, resets the mock
#   ./incident.sh restart final          # starts the EXISTING copy .run/incident-final again, with your repairs in it
#
# `start` builds a fresh copy from the frozen skeleton (solutions/base) + the solutions: your app/ is neither read nor
# changed. Configuration of the copy: .run/incident-<name>/incident.env. Repairs of the final: edit that copy, then `restart`.
# Requires free port 8060 (stop your own app). After `stop`, start your own app again.
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
PIDF=.run/incident.pid
mkdir -p .run/logs

# scenarios: the state (--after), flaws (modules rolled back to the version from before the fix; "-" = none), the mock profile, env
# (some flaws are configuration, not code — e.g. a pool that is too small: LLM_SLOTS=4 on the final state)
scenario() {
  case "$1" in
    final)    echo "17 F9,F10,F16 default LLM_SLOTS=4 FAQ_TTL_S=30" ;;
    final-b)  echo "17 - default LLM_CONNECTIONS=4 FAQ_TTL_S=30" ;;
    reference) echo "17 - default FAQ_TTL_S=30" ;;
    mini-I)   echo "3 - default LLM_SLOTS=4" ;;
    mini-II)  echo "7 F2 default" ;;
    mini-III) echo "11 F5 overload" ;;
    mini-IV)  echo "13 F18 default" ;;
    *) echo "" ;;
  esac
}

require_free_port() {
  if lsof -tiTCP:8060 -sTCP:LISTEN >/dev/null 2>&1; then
    echo "port 8060 is in use — stop your own app (Ctrl+C) and try again"; exit 2
  fi
}

launch() {  # name → starts the copy .run/incident-<name> with its incident.env and mock profile
  local target=.run/incident-$1 profile
  profile=$(cat "$target/mock-profile")
  curl -s -X POST 127.0.0.1:8061/admin/reset >/dev/null
  curl -s -X POST "127.0.0.1:8061/admin/profile/$profile" >/dev/null
  (cd "$target" && set -a && . ./incident.env && set +a && APP_VARIANT="incident-$1" exec ../../.venv/bin/uvicorn \
    app.main:app --port 8060 --no-access-log) > .run/logs/incident.log 2>&1 &
  echo $! > "$PIDF"
  for _ in $(seq 1 100); do curl -fsS 127.0.0.1:8060/diag/ping >/dev/null 2>&1 && return 0; sleep 0.2; done
  echo "the app did not come up — see .run/logs/incident.log"; exit 1
}

case "${1:-}" in
  start)
    require_free_port
    if [ "${2:-}" = "custom" ]; then
      AFTER=$3; FLAWS=${4:-}; PROFILE=${5:-default}; NAME=custom
    else
      read -r AFTER FLAWS PROFILE ENVS <<<"$(scenario "${2:-final}")"
      [ "$FLAWS" = "-" ] && FLAWS=""
      NAME=${2:-final}
      [ -n "$AFTER" ] || { echo "unknown scenario: ${2:-}"; exit 2; }
    fi
    TARGET=.run/incident-$NAME
    $PY scripts/overlay.py --after "$AFTER" ${FLAWS:+--flaws "$FLAWS"} --target "$TARGET" >/dev/null
    printf '%s\n' ${ENVS:-} > "$TARGET/incident.env"
    echo "$PROFILE" > "$TARGET/mock-profile"
    launch "$NAME"
    echo "incident '$NAME' is running on :8060 (pid $(cat $PIDF)). Now: ./incident.sh traffic — and go to Grafana: http://127.0.0.1:3060"
    ;;
  restart)
    NAME=${2:-final}
    [ -f ".run/incident-$NAME/incident.env" ] || { echo "no copy .run/incident-$NAME — first: ./incident.sh start $NAME"; exit 2; }
    require_free_port
    launch "$NAME"
    echo "your repaired copy of '$NAME' is running on :8060 (pid $(cat $PIDF))"
    ;;
  traffic)
    D=${DURATION:-240s}; D=${D%s}
    $PY scripts/measure.py "${2:-incident}" --brief --inflow-s "$D" -- run -q -e DURATION="${D}s" -o experimental-prometheus-rw /scripts/incident.js
    ;;
  stop)
    if [ -f "$PIDF" ]; then
      P=$(cat "$PIDF")
      kill "$P" 2>/dev/null || true
      # after SIGTERM uvicorn waits for in-flight requests (in incidents they can last minutes) — after 5 s we force-kill it
      for _ in $(seq 1 25); do kill -0 "$P" 2>/dev/null || break; sleep 0.2; done
      kill -9 "$P" 2>/dev/null || true
      for _ in $(seq 1 25); do lsof -tiTCP:8060 -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.2; done
      rm -f "$PIDF"
    fi
    curl -s -X POST 127.0.0.1:8061/admin/reset >/dev/null || true
    echo "incident stopped, the mock has been reset"
    ;;
  *)
    sed -n '2,17p' "$0"; exit 1 ;;
esac
