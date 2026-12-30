# Ex. 17 — hint 2 (commands)

- `python scripts/compare_with_claude.py --mock-only` → `results/ex17-comparison.json` (the `mock` section: `total_mean_s`,
  `total_p50_s`, `total_p90_s`, `ttft_p50_s`, `tok_per_s_p50`, `samples`).
- The real sample without a key: `exercises/data/ex17_claude_sample.json`.
- For L = λ·W take `total_mean_s`. The percentiles serve the headroom and the timeouts — with n = 8 look at the points.
- Your own measurement: a key only in the shell (`read -s ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY`), without
  `--mock-only`, ≈ $0.005; afterwards `unset ANTHROPIC_API_KEY`.
