import json

from ledger import Ledger


def test_roundtrip(tmp_path):
    ledger = Ledger(tmp_path / "l.json")
    ledger.add("coffee", 3.5)
    ledger.add("rent", 1200.0)
    assert ledger.entries() == [("coffee", 3.5), ("rent", 1200.0)]


def test_reads_existing_file(tmp_path):
    path = tmp_path / "l.json"
    path.write_text(json.dumps([{"item": "tea", "amount": 2.25}]))
    assert Ledger(path).entries() == [("tea", 2.25)]
