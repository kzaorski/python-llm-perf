# Ex. 17 — hint 3 (calculation)

Slots = λ × the **mean** W. Summaries: 20/s × 1.34 s ≈ **27** in flight on average; 32 slots leave ~16% headroom — little for
bursts, so the wait budget (ex. 12) has to do its part. Replies of 700 tokens: 20/s × 3.62 s ≈ **72** — 32 slots are not
enough, the capacity would be 32 / 3.62 ≈ 9/s.
Headroom: from the variability of traffic and from the measured wait in a ramp (ex. 3), not from the "p90" of eight samples.
Read timeout of the short calls: a multiple of the longest silence seen, not the maximum (the tail at other hours can be longer).
