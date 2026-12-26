import sys

from ledger import Ledger

ledger = Ledger(sys.argv[1] + "/ledger.json")
ledger.add("coffee", 3.5)
ledger.add("rent", 1200.0)
