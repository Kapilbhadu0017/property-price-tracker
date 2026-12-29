"""Upload the newest results to the Google Sheet.

    python sheet_changes.py            -> all sites
    python sheet_changes.py preston    -> one site

Each site has 3 tabs (full list, changes, health). The Overview tab has one line per site, so
you can see at a glance what broke and where. One site failing doesn't stop the others.
"""
import csv
import os
import sys
from datetime import date
from pathlib import Path

import gspread

from common import SITES, ScrapeError, log_error, retry, step
from compare import load, compare

KEY_FILE = os.path.expanduser("~/.config/property-scraper/service_account.json")
SHEET_ID_FILE = os.path.expanduser("~/.config/property-scraper/sheet_id.txt")
HEADER = ["date", "change", "address", "old", "new", "street_id"]
HEALTH_HEADER = ["date", "received_rows", "total_rows", "status", "where", "error", "time"]
OVERVIEW_HEADER = ["site", "last_run", "status", "listings", "not_updated_today", "changes_today", "where", "error"]

today = str(date.today())


def open_book():
    gc = gspread.service_account(KEY_FILE)
    gc.set_timeout(60)  # never hang forever
    return gc.open_by_key(Path(SHEET_ID_FILE).read_text().strip())


def get_tab(book, name, index=None):
    """Return the tab with this name. Create it if it doesn't exist yet."""
    try:
        return book.worksheet(name)
    except gspread.WorksheetNotFound:
        print("Creating tab:", name)
        return book.add_worksheet(name, rows=1000, cols=26, index=index)


def replace_tab(tab, rows):
    """Write rows from A1, then clear what's left below. (Clearing first could leave an empty tab.)"""
    if len(rows) > tab.row_count:
        tab.add_rows(len(rows) - tab.row_count)
    tab.update(rows, "A1", value_input_option="USER_ENTERED")
    if len(rows) < tab.row_count:
        tab.batch_clear([f"A{len(rows) + 1}:Z{tab.row_count}"])


def read_health(site):
    """The site's run log. Older rows have fewer columns, so fill them up."""
    path = Path(SITES[site]["health_file"])
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [row + [""] * (len(HEALTH_HEADER) - len(row)) for row in csv.reader(f)]


def build_changes(snapshots):
    """Compare the 2 newest snapshots. Returns the rows for the Changes tab."""
    # No snapshot for today = today's scrape failed (see Health tab). Then the 2 newest files are
    # OLD ones, and logging their changes again would repeat old changes under today's date.
    if len(snapshots) < 2 or snapshots[-1].stem != today:
        print("No new pair of snapshots today, so no changes are logged")
        return []
    print(f"Comparing {snapshots[-2]} -> {snapshots[-1]}")
    added, removed, price_changes, status_changes = compare(load(snapshots[-2]), load(snapshots[-1]))

    change_rows = []
    for row in added:
        change_rows.append([today, "NEW", row['address'], "", row['price'], row['street_id']])
    for row in removed:
        change_rows.append([today, "REMOVED", row['address'], row['price'], "", row['street_id']])
    for row, old_price, new_price in price_changes:
        change_rows.append([today, "PRICE DROP" if (new_price < old_price) else "PRICE RISE", row['address'], old_price, new_price, row['street_id']])
    for row, old_status, new_status in status_changes:
        change_rows.append([today, "STATUS", row['address'], old_status, new_status, row['street_id']])
    return change_rows


def upload_site(book, site):
    """Fill the site's 3 tabs. Returns how many changes are logged for today."""
    list_tab, changes_tab, health_tab = SITES[site]["tabs"]
    snapshots = sorted(Path(SITES[site]["data_dir"]).glob("*.csv"))

    # Health goes first, so it is up to date even if something below breaks.
    with step(f"'{health_tab}' tab"):
        replace_tab(get_tab(book, health_tab), [HEALTH_HEADER] + read_health(site))

    with step("comparing snapshots"):
        change_rows = build_changes(snapshots)

    with step(f"'{changes_tab}' tab"):
        ws = get_tab(book, changes_tab)
        existing = ws.get_all_values()
        if not any(existing):  # an empty tab gives [[]]
            ws.append_row(HEADER)
        seen = {(r[0], r[1], r[5]) for r in existing[1:]}  # a set
        to_add = [row for row in change_rows if (row[0], row[1], row[5]) not in seen]
        if to_add:
            ws.append_rows(to_add, value_input_option="USER_ENTERED")
        print("Skipped", len(change_rows) - len(to_add), "already logged, added", len(to_add))

    if snapshots:
        with step(f"'{list_tab}' tab"):
            with open(snapshots[-1], newline="") as f:
                replace_tab(get_tab(book, list_tab), list(csv.reader(f)))
    return len(change_rows)


def overview_row(site, changes, upload_error):
    """One line for the Overview tab: did this site work today, and if not, where did it break?"""
    health = read_health(site)
    last = health[-1] if health else [""] * len(HEALTH_HEADER)
    run_date, _, _, status, where, error, run_time = last[:7]
    # Count the saved listings (the health row also counts finished sales on Redmove).
    snapshots = sorted(Path(SITES[site]["data_dir"]).glob("*.csv"))
    rows = load(snapshots[-1]).values() if snapshots else []
    old_rows = [row for row in rows if not row.get("last_seen", "").startswith(today)]
    if run_date != today:
        status, where, error = "DID NOT RUN", "before the scrape finished", "no health row for today, see: journalctl --user -u property-scraper"
    if upload_error:
        status = "UPLOAD ERROR" if status == "OK" else f"{status} + UPLOAD ERROR"
        where = f"{where} / {upload_error.where}".strip(" /")
        error = f"{error} / {upload_error}".strip(" /")
    return [SITES[site]["name"], f"{run_date} {run_time}".strip(), status, len(rows), len(old_rows), changes, where, error]


def main(only=None):
    if only and only not in SITES:
        print(f"Unknown site: {only}. Use one of: {', '.join(SITES)}")
        return 1
    failed = False
    try:
        book = retry(open_book, "opening the Google Sheet")
    except ScrapeError as e:
        log_error("sheet", e.where, e)
        print(f"Sheet: ERROR | where: {e.where} | what: {e}")
        return 1

    overview = []
    for site in SITES:
        if only and site != only:
            continue
        print(f"--- {SITES[site]['name']}")
        changes, upload_error = "", None
        try:
            changes = upload_site(book, site)
        except ScrapeError as e:
            failed, upload_error = True, e
            log_error(site, e.where, e)
            print(f"{SITES[site]['name']}: UPLOAD ERROR | where: {e.where} | what: {e}")
        overview.append(overview_row(site, changes, upload_error))

    if not only:
        try:
            with step("'Overview' tab"):
                replace_tab(get_tab(book, "Overview", index=0), [OVERVIEW_HEADER] + overview)
        except ScrapeError as e:
            failed = True
            log_error("sheet", e.where, e)
            print(f"Sheet: ERROR | where: {e.where} | what: {e}")
    for row in overview:
        print(row)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
