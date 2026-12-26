import json
from pathlib import Path


class Ledger:
    def __init__(self, path):
        self.path = Path(path)

    def entries(self):
        if not self.path.exists():
            return []
        rows = json.loads(self.path.read_text())
        return [(r["item"], r["amount"] / 100 if r.get("v") == 2 else r["amount"])
                for r in rows]

    def add(self, item, amount):
        self._save(self.entries() + [(item, amount)])

    def _save(self, entries):
        rows = [{"item": i, "amount": round(a * 100), "v": 2} for i, a in entries]
        self.path.write_text(json.dumps(rows))

    def total(self):
        return sum(a for _, a in self.entries())
