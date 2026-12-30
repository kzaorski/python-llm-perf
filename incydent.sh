#!/usr/bin/env bash
# incydent.sh — uruchamia aplikację w stanie „po wszystkich ćwiczeniach" z PRZYWRÓCONYMI wadami.
# Diagnozujesz przez Grafanę (Tempo / Prometheus) i /diag — NIE czytaj kodu w .run/incydent-*.
#
#   ./incydent.sh start final            # finał (ćw. 18): kilka wad naraz
#   ./incydent.sh start final-b          # zadanie transferowe ćw. 18: jedna wada w postaci, której tu jeszcze nie było
#   ./incydent.sh start mini-II          # mini-incydenty po blokach: mini-I … mini-IV
#   ./incydent.sh start wzorzec          # zdrowy stan po ćw. 17, ta sama konfiguracja testu
#   ./incydent.sh start własny 12 W7     # dowolny stan: --do 12 z przywróconą W7
#   ./incydent.sh ruch [nazwa]           # ruch incydentu (k6, ~4 min) → wyniki/<nazwa>.json, <nazwa>-przebieg.json
#   CZAS=60s ./incydent.sh ruch x        # krótszy przebieg (final-b)
#   ./incydent.sh stop                   # zatrzymuje aplikację incydentu, resetuje atrapę
#   ./incydent.sh restart final          # uruchamia ponownie ISTNIEJĄCĄ kopię .run/incydent-final, z Twoimi naprawami
#
# `start` buduje świeżą kopię z zamrożonego szkieletu (solutions/base) + rozwiązań: Twojego app/ nie czyta ani nie
# zmienia. Konfiguracja kopii: .run/incydent-<nazwa>/incydent.env. Naprawy finału: edytuj tę kopię, potem `restart`.
# Wymaga wolnego portu 8060 (zatrzymaj własną aplikację). Po `stop` uruchom znów swoją aplikację.
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
PIDF=.run/incydent.pid
mkdir -p .run/logs

# scenariusze: stan (--do), wady (moduły cofnięte do wersji sprzed naprawy; "-" = brak), profil atrapy, env
# (część wad to konfiguracja, nie kod — np. za mała pula: LLM_SLOTY=4 na stanie końcowym)
scenariusz() {
  case "$1" in
    final)    echo "17 W9,W10,W16 domyslny LLM_SLOTY=4 FAQ_TTL_S=30" ;;
    final-b)  echo "17 - domyslny LLM_POLACZENIA=4 FAQ_TTL_S=30" ;;
    wzorzec)  echo "17 - domyslny FAQ_TTL_S=30" ;;
    mini-I)   echo "3 - domyslny LLM_SLOTY=4" ;;
    mini-II)  echo "7 W2 domyslny" ;;
    mini-III) echo "11 W5 przeciazenie" ;;
    mini-IV)  echo "13 W18 domyslny" ;;
    *) echo "" ;;
  esac
}

wymagaj_wolnego_portu() {
  if lsof -tiTCP:8060 -sTCP:LISTEN >/dev/null 2>&1; then
    echo "port 8060 zajęty — zatrzymaj własną aplikację (Ctrl+C) i spróbuj ponownie"; exit 2
  fi
}

odpal() {  # nazwa → uruchamia kopię .run/incydent-<nazwa> z jej incydent.env i profilem atrapy
  local cel=.run/incydent-$1 profil
  profil=$(cat "$cel/profil-atrapy")
  curl -s -X POST 127.0.0.1:8061/admin/reset >/dev/null
  curl -s -X POST "127.0.0.1:8061/admin/profile/$profil" >/dev/null
  (cd "$cel" && set -a && . ./incydent.env && set +a && APP_WARIANT="incydent-$1" exec ../../.venv/bin/uvicorn \
    app.main:app --port 8060 --no-access-log) > .run/logs/incydent.log 2>&1 &
  echo $! > "$PIDF"
  for _ in $(seq 1 100); do curl -fsS 127.0.0.1:8060/diag/ping >/dev/null 2>&1 && return 0; sleep 0.2; done
  echo "aplikacja nie wstała — zobacz .run/logs/incydent.log"; exit 1
}

case "${1:-}" in
  start)
    wymagaj_wolnego_portu
    if [ "${2:-}" = "własny" ] || [ "${2:-}" = "wlasny" ]; then
      DO=$3; WADY=${4:-}; PROFIL=${5:-domyslny}; NAZWA=wlasny
    else
      read -r DO WADY PROFIL ENVS <<<"$(scenariusz "${2:-final}")"
      [ "$WADY" = "-" ] && WADY=""
      NAZWA=${2:-final}
      [ -n "$DO" ] || { echo "nieznany scenariusz: ${2:-}"; exit 2; }
    fi
    CEL=.run/incydent-$NAZWA
    $PY scripts/nakladka.py --do "$DO" ${WADY:+--wady "$WADY"} --cel "$CEL" >/dev/null
    printf '%s\n' ${ENVS:-} > "$CEL/incydent.env"
    echo "$PROFIL" > "$CEL/profil-atrapy"
    odpal "$NAZWA"
    echo "incydent '$NAZWA' działa na :8060 (pid $(cat $PIDF)). Teraz: ./incydent.sh ruch — i do Grafany: http://127.0.0.1:3060"
    ;;
  restart)
    NAZWA=${2:-final}
    [ -f ".run/incydent-$NAZWA/incydent.env" ] || { echo "nie ma kopii .run/incydent-$NAZWA — najpierw: ./incydent.sh start $NAZWA"; exit 2; }
    wymagaj_wolnego_portu
    odpal "$NAZWA"
    echo "Twoja naprawiona kopia '$NAZWA' działa na :8060 (pid $(cat $PIDF))"
    ;;
  ruch)
    D=${CZAS:-240s}; D=${D%s}
    $PY scripts/pomiar.py "${2:-incydent}" --krotko --dopływ-s "$D" -- run -q -e CZAS="${D}s" -o experimental-prometheus-rw /scripts/incydent.js
    ;;
  stop)
    if [ -f "$PIDF" ]; then
      P=$(cat "$PIDF")
      kill "$P" 2>/dev/null || true
      # uvicorn po SIGTERM czeka na żądania w toku (w incydentach bywają minutowe) — po 5 s dobijamy
      for _ in $(seq 1 25); do kill -0 "$P" 2>/dev/null || break; sleep 0.2; done
      kill -9 "$P" 2>/dev/null || true
      for _ in $(seq 1 25); do lsof -tiTCP:8060 -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.2; done
      rm -f "$PIDF"
    fi
    curl -s -X POST 127.0.0.1:8061/admin/reset >/dev/null || true
    echo "incydent zatrzymany, atrapa zresetowana"
    ;;
  *)
    sed -n '2,17p' "$0"; exit 1 ;;
esac
