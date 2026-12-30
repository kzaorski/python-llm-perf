# Ćw. 11 — podpowiedź 3 (pseudokod)

```python
class Wylacznik:
    def czy_pytac_a(self):
        if self.stan == "zamkniety": return True
        if self.stan == "otwarty" and now() >= self.otwarty_do: self._ustaw("polotwarty")
        if self.stan == "polotwarty" and not self.probka_w_toku:
            self.probka_w_toku = True; return True
        return False
    def sukces(self): self.awarie = 0; self._ustaw("zamkniety")
    def awaria(self, probka):
        self.awarie += 1
        if probka or self.awarie >= PROG_AWARII:
            self._ustaw("otwarty"); self.otwarty_do = now() + CZAS_OTWARCIA_S

# funkcja wywołania
if cb.czy_pytac_a():
    probka = cb.stan == "polotwarty"
    try: ...a...; cb.sukces()
    except <awaria>: cb.awaria(probka)
    finally:
        if probka: cb.probka_w_toku = False      # także po CancelledError
return ...b...
```
Jeszcze jedna pułapka: wynik wywołania, które ruszyło przed otwarciem wyłącznika, nie powinien go zamykać. `python check.py ex11`.
