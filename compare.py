"""Compare two daily snapshots and report what changed.

Usage:
    python3 compare.py                      # compares the 2 newest files in data/
    python3 compare.py OLD.csv NEW.csv      # compares two files you choose (e.g. for testing)

Reports: new listings, removed listings, price changes (drops and rises), status changes.
"""

import csv
import sys
from pathlib import Path


def load(path):
    """Read a snapshot CSV into a dict: street_id -> row (row is a dict of columns)."""
    listings = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            listings[row["street_id"]] = row
    return listings


def to_number(price):
    """'895,000' -> 895000. Returns None if the price is empty or not a number (e.g. 'POA')."""
    cleaned = price.replace(",", "").replace("£", "").strip()
    if cleaned.isdigit():
        return int(cleaned)
    return None


def compare(old, new):
    """Compare two snapshots (dicts from load()). Returns 4 lists of changes."""
    old_ids = set(old)   # set() of a dict = its keys = the street_ids
    new_ids = set(new)

    added = []
    for sid in new_ids - old_ids:          # in new, not in old
        added.append(new[sid])

    removed = []
    for sid in old_ids - new_ids:          # in old, not in new
        removed.append(old[sid])

    price_changes = []
    status_changes = []
    for sid in old_ids & new_ids:          # & = in BOTH snapshots
        before = old[sid]
        after = new[sid]

        old_price = to_number(before["price"])
        new_price = to_number(after["price"])
        if old_price is not None and new_price is not None and old_price != new_price:
            price_changes.append((after, old_price, new_price))

        if before["status"] != after["status"]:
            status_changes.append((after, before["status"], after["status"]))

    return added, removed, price_changes, status_changes


def print_report(added, removed, price_changes, status_changes):
    print(f"\nNEW LISTINGS ({len(added)})")
    for row in added:
        print(f"  + {row['address']}  £{row['price']}  [{row['status']}]")

    print(f"\nREMOVED LISTINGS ({len(removed)})")
    for row in removed:
        print(f"  - {row['address']}  £{row['price']}  [{row['status']}]")

    print(f"\nPRICE CHANGES ({len(price_changes)})")
    for row, old_price, new_price in price_changes:
        diff = new_price - old_price
        label = "DROP" if diff < 0 else "RISE"
        print(f"  {label}: {row['address']}  £{old_price:,} -> £{new_price:,}  ({diff:+,})")

    print(f"\nSTATUS CHANGES ({len(status_changes)})")
    for row, old_status, new_status in status_changes:
        print(f"  {row['address']}  {old_status} -> {new_status}")


def main():
    if len(sys.argv) == 3:
        old_path, new_path = sys.argv[1], sys.argv[2]
    else:
        snapshots = sorted(Path("data").glob("*.csv"))   # names are dates, so sorted = oldest first
        if len(snapshots) < 2:
            print("Need at least 2 snapshots in data/ to compare.")
            return
        old_path, new_path = snapshots[-2], snapshots[-1]

    print(f"Comparing {old_path}  ->  {new_path}")
    old = load(old_path)
    new = load(new_path)
    print(f"Listings: {len(old)} before, {len(new)} now")

    print_report(*compare(old, new))


if __name__ == "__main__":
    main()
