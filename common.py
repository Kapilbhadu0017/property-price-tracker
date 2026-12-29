"""Shared by all the site scrapers: the site list, retries, checks, saving and error reports.

When something breaks, the report says WHERE it broke and WHAT the error was in 3 places:
  - the site's health file (-> its Health tab and the Overview tab in the Sheet)
  - errors.log (with the full traceback)
  - the terminal / journal

One broken listing or page is skipped and the rest is still scraped. After an incomplete scrape,
the listings we got are saved, and the ones we didn't get keep their old data and their old
last_seen time. So a bad day never logs fake "REMOVED" rows.
"""
import csv
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import requests

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

# One entry per site. tabs = (full list, changes, health) in the Google Sheet.
SITES = {
    "redmove": {
        "name": "Redmove", "data_dir": "data", "health_file": "health.csv",
        "tabs": ("Sheet1", "Changes", "Health"),
    },
    "preston": {
        "name": "Preston Baker", "data_dir": "data_preston", "health_file": "health_preston.csv",
        "tabs": ("Preston Listings", "Preston Changes", "Preston Health"),
    },
    "linley": {
        "name": "Linley & Simpson", "data_dir": "data_linley", "health_file": "health_linley.csv",
        "tabs": ("Linley Listings", "Linley Changes", "Linley Health"),
    },
    "rmenglish": {
        "name": "RM English", "data_dir": "data_rmenglish", "health_file": "health_rmenglish.csv",
        "tabs": ("RM English Listings", "RM English Changes", "RM English Health"),
    },
}


MAX_PROBLEMS = 3  # stop a scrape after this many broken listings / pages


class ScrapeError(Exception):
    """An error that also remembers where it happened, e.g. where='page 3, card 5'."""

    def __init__(self, where, what):
        super().__init__(what)
        self.where = where


def describe(error):
    """Short one-line text for an error (the first line is enough; errors.log has the rest)."""
    lines = str(error).strip().splitlines()
    return f"{type(error).__name__}: {lines[0] if lines else 'no details'}"[:300]


@contextmanager
def step(where):
    """Use as `with step("page 3"):`. Any crash inside gets labelled with that place."""
    try:
        yield
    except ScrapeError:
        raise  # already labelled by a more exact step inside
    except Exception as e:
        raise ScrapeError(where, describe(e)) from e


class TooManyProblems(Exception):
    """Raised to stop a scrape that keeps failing, so we don't hammer a broken site."""


class Run:
    """One scrape: the rows found so far, the site's total and the problems on the way."""

    def __init__(self, site):
        self.site = site
        self.rows = []
        self.ids = set()
        self.total = None
        self.problems = []

    def add(self, row):
        """Keep a row, unless we already have that listing."""
        if not row["street_id"]:
            raise ValueError("this listing has no id")
        if row["street_id"] not in self.ids:
            self.ids.add(row["street_id"])
            self.rows.append(row)

    @contextmanager
    def step(self, where):
        """Use as `with run.step("page 3"):`. A crash inside is written down, then we carry on."""
        try:
            yield
        except TooManyProblems:
            raise
        except Exception as e:
            problem = e if isinstance(e, ScrapeError) else ScrapeError(where, describe(e))
            self.problems.append(problem)
            print(f"PROBLEM at {problem.where}: {problem}")
            log_error(self.site, problem.where, e)
            if len(self.problems) >= MAX_PROBLEMS:
                raise TooManyProblems()


def retry(func, where, tries=3, wait=5):
    """Call func(). If it fails, wait and try again. After the last try, raise a ScrapeError."""
    for attempt in range(1, tries + 1):
        try:
            return func()
        except Exception as e:
            print(f"{where}: try {attempt} of {tries} failed: {describe(e)}")
            if attempt == tries:
                raise ScrapeError(where, f"{describe(e)} (after {tries} tries)") from e
            time.sleep(wait)


def get_page(url, where):
    """Download a page as text. Retries, and treats 403/404/500 as errors."""
    def download():
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        response.raise_for_status()
        return response.text
    return retry(download, where)


def log_error(site, where, error):
    """Add the full details to errors.log."""
    with open("errors.log", "a") as f:
        f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} | {site} | {where}\n")
        f.write("".join(traceback.format_exception(error)))


def save_csv(rows, path):
    """Write rows to a CSV file (header = the dict keys). Creates the folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temporary file first, so a crash halfway can't leave half a snapshot.
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)
    print(f"Saved {len(rows)} rows to {path}")


def check_rows(rows):
    """Catch a site redesign: the rows are there, but a field came back blank.

    Every row needs an id and an address. Price and status may be blank on a few rows only.
    """
    for field, allowed in (("street_id", 0), ("address", 0), ("price", 0.2), ("status", 0.2)):
        blank = 0
        for row in rows:
            if not str(row.get(field) or "").strip():
                blank += 1
        if blank > allowed * len(rows):
            raise ScrapeError(f"checking '{field}'", f"{blank} of {len(rows)} rows have no {field} (site layout changed?)")


def ok_today(site):
    """True if this site already had a complete scrape today."""
    path = Path(SITES[site]["health_file"])
    if not path.exists():
        return False
    with open(path, newline="") as f:
        return any(row[0] == date.today().isoformat() and row[3] == "OK" for row in csv.reader(f))


def scrape_once(site, scrape):
    """Run scrape(run) and return the run, whatever happens inside."""
    run = Run(site)
    try:
        with run.step("scraping"):
            scrape(run)
            if run.total is None and not run.problems:
                raise ScrapeError("reading the site's total", "the total was not found (site layout changed?)")
    except TooManyProblems:
        print(f"Stopped after {MAX_PROBLEMS} problems")
    print(f"Got {len(run.rows)} out of {run.total} rows")
    return run


def old_rows_to_keep(snapshots, run, columns):
    """Listings from the last snapshot that this incomplete scrape didn't reach."""
    kept = []
    with open(snapshots[-1], newline="") as f:
        for old in csv.DictReader(f):
            if old["street_id"] not in run.ids:
                row = {column: old.get(column, "") for column in columns}
                # Snapshots from before 12-20 have no last_seen, so use the date of the file.
                row["last_seen"] = old.get("last_seen") or snapshots[-1].stem
                kept.append(row)
    return kept


def run_site(site, scrape, keep=None, wait=30):
    """Run one scraper safely. Returns 0 if all is fine, 1 if something broke.

    scrape(run) must call run.add(row) for each listing and set run.total = the number of
    listings the site says it has.
    keep(row) is optional: rows where it returns False are dropped after the count check.
    With --if-needed on the command line, a site that is already OK today is skipped.
    """
    config = SITES[site]
    if "--if-needed" in sys.argv and ok_today(site):
        print(f"{config['name']}: already OK today, skipped")
        return 0

    run = scrape_once(site, scrape)
    if not run.problems and len(run.rows) != run.total:
        # A listing can be added or removed while we scrape, so try once more.
        print(f"The count doesn't match, trying again in {wait} seconds")
        time.sleep(wait)
        second = scrape_once(site, scrape)
        if not second.problems or len(second.rows) > len(run.rows):
            run = second

    # What is the result?
    where, error = "", ""
    if run.total is not None and len(run.rows) < run.total:
        status = f"Missing {run.total - len(run.rows)}" if run.rows else "Empty"
    elif run.total is not None and len(run.rows) > run.total:
        status = f"Extra {len(run.rows) - run.total}"
    elif run.problems:
        status = "ERROR"
    elif not run.rows:
        status = "Empty"
    else:
        status = "OK"
    if run.problems:
        where, error = run.problems[0].where, str(run.problems[0])
        if len(run.problems) > 1:
            error += f" (+{len(run.problems) - 1} more, see errors.log)"
    elif status != "OK":
        where, error = "counting rows", f"got {len(run.rows)} rows, the site says {run.total}"

    # Save what we got.
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        rows = [{**row, "last_seen": now} for row in run.rows if keep is None or keep(row)]
        if len(rows) != len(run.rows):
            print(f"Dropped {len(run.rows) - len(rows)} rows that are not for sale")
        snapshots = sorted(Path(config["data_dir"]).glob("*.csv"))
        if not rows:
            print("No rows to save")
        else:
            check_rows(rows)
            with step("saving the snapshot"):
                if status == "OK":
                    save_csv(rows, Path(config["data_dir"]) / f"{now[:10]}.csv")
                elif snapshots:
                    kept = old_rows_to_keep(snapshots, run, list(rows[0]))
                    save_csv(rows + kept, Path(config["data_dir"]) / f"{now[:10]}.csv")
                    error += f" | saved {len(rows)} fresh, kept {len(kept)} old"
                else:
                    error += " | not saved: a site's first snapshot must be complete"
    except ScrapeError as e:
        status, where, error = "ERROR", e.where, f"{e} | nothing saved"
        log_error(site, e.where, e)

    with open(config["health_file"], "a", newline="") as f:
        csv.writer(f).writerow([now[:10], len(run.rows), run.total, status, where, error, now[11:]])
    if status == "OK":
        print(f"{config['name']}: OK")
        return 0
    print(f"{config['name']}: {status} | where: {where} | what: {error}")
    return 1
