import sys

from ledger import Ledger

for item, amount in Ledger(sys.argv[1] + "/ledger.json").entries():
    print(item, f"{amount:.2f}")
