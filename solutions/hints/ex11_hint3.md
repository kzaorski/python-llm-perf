# Ex. 11 — hint 3 (pseudocode)

```python
class CircuitBreaker:
    def should_try_a(self):
        if self.state == "closed": return True
        if self.state == "open" and now() >= self.open_until: self._set_state("half_open")
        if self.state == "half_open" and not self.probe_in_flight:
            self.probe_in_flight = True; return True
        return False
    def success(self): self.failures = 0; self._set_state("closed")
    def failure(self, probe):
        self.failures += 1
        if probe or self.failures >= FAILURE_THRESHOLD:
            self._set_state("open"); self.open_until = now() + OPEN_DURATION_S

# invoke()
if cb.should_try_a():
    probe = cb.state == "half_open"
    try: ...a...; cb.success()
    except <outage>: cb.failure(probe)
    finally:
        if probe: cb.probe_in_flight = False      # also after CancelledError
return ...b...
```
One more trap: a result of a call that started before the breaker opened should not close it. `python check.py ex11`.
