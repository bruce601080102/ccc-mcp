"""Local cache diagnostics. Never add call samples to the provider's turn totals."""
from collections import OrderedDict

LIMIT = 48  # Keep the usage event within the console's JSON event budget.


def sample(total, read):
    if type(total) is int and type(read) is int and 0 <= read <= total and 0 < total <= 10**12:
        return {"input": total, "read": read, "pct": round(100 * read / total, 2)}
    return None


class CallTrace:
    def __init__(self):
        self.calls = OrderedDict()
        self.skipped = 0
        self.reset_at = 0

    def boundary(self):
        self.reset_at = len(self.calls) + self.skipped

    def add(self, key, total, read, model=None):
        # Multiple Claude content blocks can share one message ID. Keep its last usage.
        self.calls[key] = (sample(total, read), model)
        if len(self.calls) > LIMIT:
            self.calls.popitem(last=False)
            self.skipped += 1

    def report(self, prior=None):
        if not any(row for row, _ in self.calls.values()):
            return None
        state = dict(prior or {}) if not self.skipped else {}
        rows = []
        for index, (data, model) in enumerate(self.calls.values(), self.skipped):
            if self.reset_at and index == self.reset_at:
                state = {}
            if not data:
                rows.append(None)
                state = {}
                continue
            row = data.copy()
            rows.append(row)
            if model != state.get("model"):
                state = {}
            if model:
                state["model"] = model
            if row["input"] < 1024:
                state = {}
                continue
            pct = row["pct"]
            baseline = state.get("baseline")
            if baseline is not None:
                if pct >= baseline - 10:
                    row.update(event="recovery", baseline=baseline)
                    state.pop("baseline")
                else:
                    continue
            high = state.get("high", [])
            if len(high) == 2 and min(high) - pct >= 30:
                state["baseline"] = min(high)
                row.update(event="drop", baseline=min(high))
                state.pop("high")
            else:
                state["high"] = (high + [pct])[-2:] if pct >= 60 else []
        if self.reset_at == len(rows) + self.skipped:
            state = {}
        return {"calls": rows, "skipped": self.skipped, "state": state}
