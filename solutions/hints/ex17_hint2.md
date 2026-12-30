# Ćw. 17 — podpowiedź 2 (polecenia)

- `python scripts/porownaj_z_claude.py --tylko-atrapa` → `wyniki/ex17-porownanie.json` (sekcja `atrapa`: `calosc_srednia_s`, `calosc_p50_s`, `calosc_p90_s`, `ttft_p50_s`, `tok_na_s_p50`, `probki`).
- Prawdziwa próbka bez klucza: `exercises/data/ex17_probka_claude.json`.
- Do L = λ·W bierz średnią (`calosc_srednia_s`). Percentyle służą zapasowi i timeoutom — przy n = 8 patrz na punkty.
- Własny pomiar: klucz tylko w powłoce (`read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY`), bez `--tylko-atrapa`,
  ≈ $0.005; potem `unset ANTHROPIC_API_KEY`.
