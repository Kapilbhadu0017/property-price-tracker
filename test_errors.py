"""Break things on purpose and check that the report says where and what.

Run with: .venv/bin/python test_errors.py   (uses a temp folder, no internet, no Google Sheet)
"""
import csv
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import requests

import common
import linley
import preston
import sheet_changes

common.time.sleep = lambda seconds: None  # don't wait in tests
today = date.today().isoformat()


def make_rows(count, **changes):
    return [{"street_id": f"id{n}", "address": f"{n} Test Street", "price": "100,000", "status": "For Sale", **changes} for n in range(count)]


def last_health(site="preston"):
    with open(common.SITES[site]["health_file"], newline="") as f:
        return list(csv.reader(f))[-1]


def snapshot(site="preston"):
    return Path(common.SITES[site]["data_dir"]) / f"{today}.csv"


def fake_download(answers):
    """Replace requests.get. answers(url) returns (status code, html) or raises."""
    def get(url, **options):
        assert options.get("timeout"), "a request without a timeout can hang forever"
        response = requests.Response()
        response.status_code, html = answers(url)
        response.url, response._content, response.encoding = url, html.encode(), "utf-8"
        return response
    common.requests.get = get


def gives(rows, total):
    """A fake scraper that finds these rows."""
    def scrape(run):
        run.total = total
        for row in rows:
            run.add(row)
    return scrape


def saved(site="preston"):
    with open(snapshot(site), newline="") as f:
        return {row["street_id"]: row for row in csv.DictReader(f)}


def save_old_snapshot(rows, days_ago=2):
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    common.save_csv(rows, Path("data_preston") / f"{day}.csv")
    return day


def test_good_scrape_is_saved():
    assert common.run_site("preston", gives(make_rows(10), 10)) == 0
    assert last_health()[:6] == [today, "10", "10", "OK", "", ""]
    assert len(saved()) == 10 and saved()["id0"]["last_seen"].startswith(today)


def test_incomplete_scrape_saves_fresh_rows_and_keeps_old_ones():
    old_day = save_old_snapshot(make_rows(10))
    assert common.run_site("preston", gives(make_rows(8, price="90,000"), 10)) == 1
    assert last_health()[3:6] == ["Missing 2", "counting rows", "got 8 rows, the site says 10 | saved 8 fresh, kept 2 old"]
    rows = saved()
    assert len(rows) == 10
    assert rows["id0"]["price"] == "90,000" and rows["id0"]["last_seen"].startswith(today)
    assert rows["id9"]["price"] == "100,000" and rows["id9"]["last_seen"] == old_day


def test_first_snapshot_must_be_complete():
    assert common.run_site("preston", gives(make_rows(8), 10)) == 1
    assert not snapshot().exists() and "not saved" in last_health()[5]


def test_count_mismatch_gets_a_second_try():
    tries = [gives(make_rows(8), 10), gives(make_rows(10), 10)]
    assert common.run_site("preston", lambda run: tries.pop(0)(run)) == 0
    assert last_health()[3] == "OK"


def test_empty_and_no_total():
    save_old_snapshot(make_rows(10))
    assert common.run_site("preston", gives([], 10)) == 1
    assert last_health()[3] == "Empty" and not snapshot().exists()
    assert common.run_site("preston", gives(make_rows(3), None)) == 1
    assert last_health()[4] == "reading the site's total"


def test_blank_prices_are_not_saved():
    save_old_snapshot(make_rows(10))
    for count in (10, 8):  # a complete and an incomplete scrape
        assert common.run_site("preston", gives(make_rows(count, price=""), 10)) == 1
        assert last_health()[4] == "checking 'price'" and "nothing saved" in last_health()[5]
        assert not snapshot().exists()


def test_dropped_rows_do_not_come_back_as_old():
    save_old_snapshot(make_rows(10))
    rows = make_rows(8)
    rows[0]["status"] = ""  # id0 is now a finished sale
    common.run_site("preston", gives(rows, 10), keep=lambda row: bool(row["status"]))
    assert "id0" not in saved() and len(saved()) == 9


def test_if_needed_only_runs_until_ok():
    calls = []
    def scrape(run):
        calls.append(1)
        gives(make_rows(10), 10)(run)
    sys.argv.append("--if-needed")
    try:
        common.run_site("preston", gives(make_rows(8), 10))
        common.run_site("preston", scrape)  # not OK yet -> runs
        common.run_site("preston", scrape)  # already OK -> skipped
    finally:
        sys.argv.remove("--if-needed")
    assert len(calls) == 1


CARD = '<a class="card" href="/property/x-pb{n}"><p class="a__address">A{n}</p><p class="a__price">£1,000</p><p class="a__meta">m</p><p class="a__badge">For Sale</p></a>'
TOTAL = '<script type="application/ld+json">[{"@type":"ItemList","numberOfItems":20}]</script>'


def preston_page(url, broken_card=None):
    page = int(url.split("page=")[1]) if "page=" in url else 1
    cards = [CARD.format(n=page * 100 + n) for n in range(10)]
    if broken_card and page == 2:
        cards[broken_card - 1] = cards[broken_card - 1].replace("a__price", "renamed")
    return 200, TOTAL + "".join(cards)


def test_one_broken_card_is_skipped_and_named():
    fake_download(preston_page)
    assert common.run_site("preston", preston.scrape) == 0
    fake_download(lambda url: preston_page(url, broken_card=3))
    assert common.run_site("preston", preston.scrape) == 1
    assert last_health()[1:5] == ["19", "20", "Missing 1", "page 2, card 3"]
    assert "AttributeError" in last_health()[5] and "saved 19 fresh, kept 1 old" in last_health()[5]
    assert "parse_card" in Path("errors.log").read_text()  # the full traceback is there


def test_one_broken_page_is_skipped_and_named():
    fake_download(preston_page)
    common.run_site("preston", preston.scrape)
    fake_download(lambda url: (403, "no") if "page=1" in url else preston_page(url))
    assert common.run_site("preston", preston.scrape) == 1
    assert last_health()[1:5] == ["10", "20", "Missing 10", "page 1"] and "403" in last_health()[5]
    assert len(saved()) == 20


def test_stops_after_too_many_problems():
    asked = []
    def down_after_page_5(url):
        page = int(url.split("page-")[1].strip("/")) if "page-" in url else 1
        asked.append(page)
        if page > 5:
            return 500, "down"
        hits = [{"crm_id": f"L{page}-{n}", "display_address": "A", "price": 1000, "status": "For Sale"} for n in range(8)]
        text = json.dumps({"hits": hits, "nbHits": 400, "nbPages": 50}, separators=(",", ":"))
        return 200, "<script>self.__next_f.push(" + json.dumps([1, text], separators=(",", ":")) + ")</script>"
    fake_download(down_after_page_5)
    assert common.run_site("linley", linley.scrape) == 1
    assert max(asked) == 8 and last_health("linley")[1:5] == ["40", "400", "Missing 360", "page 6"]


def test_no_internet():
    def offline(url):
        raise requests.ConnectionError("no internet")
    fake_download(offline)
    assert common.run_site("linley", linley.scrape) == 1
    assert last_health("linley")[3:5] == ["ERROR", "page 1"] and "no internet" in last_health("linley")[5]


def test_linley_layout_change():
    fake_download(lambda url: (200, "<html>new design</html>"))
    assert common.run_site("linley", linley.scrape) == 1
    assert last_health("linley")[4] == "page 1" and "layout changed" in last_health("linley")[5]


class FakeTab:
    def __init__(self, broken):
        self.rows, self.row_count, self.broken = [], 1000, broken

    def check(self):
        if self.broken:
            raise RuntimeError("Google said no")

    def get_all_values(self):
        self.check()
        return [[str(cell) for cell in row] for row in self.rows] or [[]]

    def update(self, rows, start, **options):
        self.check()
        self.rows[:len(rows)] = rows

    def batch_clear(self, ranges):
        self.rows = self.rows[:int(ranges[0][1:].split(":")[0]) - 1]

    def append_row(self, row):
        self.rows.append(row)

    def append_rows(self, rows, **options):
        self.rows += rows


class FakeBook:
    def __init__(self, broken_tab=None):
        self.tabs, self.broken_tab = {}, broken_tab

    def worksheet(self, name):
        return self.tabs.setdefault(name, FakeTab(name == self.broken_tab))


def test_bad_day_logs_real_changes_but_no_fake_ones():
    save_old_snapshot(make_rows(10))
    book = FakeBook()
    sheet_changes.open_book = lambda: book
    rows = make_rows(4)
    rows[0]["price"] = "90,000"
    common.run_site("preston", gives(rows, 10))  # only 4 of 10, one with a real price drop
    sheet_changes.main()
    changes = book.tabs["Preston Changes"].rows
    assert [(r[1], r[5]) for r in changes[1:]] == [("PRICE DROP", "id0")]
    overview = {row[0]: row for row in book.tabs["Overview"].rows}
    assert overview["Preston Baker"][2:6] == ["Missing 6", 10, 6, 1]

    rows = make_rows(9)
    rows[0]["price"] = "90,000"
    common.run_site("preston", gives(rows, 9))  # the retry works: id9 was really removed
    sheet_changes.main()
    sheet_changes.main()  # running twice must not add it twice
    assert [(r[1], r[5]) for r in changes[1:]] == [("PRICE DROP", "id0"), ("REMOVED", "id9")]


def test_one_broken_tab_does_not_stop_the_others():
    for site in ("redmove", "preston"):
        common.run_site(site, gives(make_rows(5), 5))
    book = FakeBook(broken_tab="Changes")
    sheet_changes.open_book = lambda: book
    assert sheet_changes.main() == 1
    overview = {row[0]: row for row in book.tabs["Overview"].rows}
    assert overview["Redmove"][2] == "UPLOAD ERROR" and overview["Redmove"][6] == "'Changes' tab"
    assert overview["Preston Baker"][2] == "OK"
    assert overview["RM English"][2] == "DID NOT RUN"
    assert len(book.tabs["Preston Listings"].rows) == 6


if __name__ == "__main__":
    tests = [(name, func) for name, func in list(globals().items()) if name.startswith("test_")]
    real_get, out, broken = requests.get, sys.stdout, 0
    for name, func in tests:
        with tempfile.TemporaryDirectory() as folder, open(os.devnull, "w") as quiet:
            os.chdir(folder)
            sys.stdout = quiet
            try:
                func()
                result = "ok"
            except Exception as e:
                broken += 1
                result = f"FAILED {type(e).__name__}: {e} (line {e.__traceback__.tb_next.tb_lineno})"
            finally:
                sys.stdout = out
                common.requests.get = real_get
                os.chdir("/")
        print(f"{name}: {result}")
    print(f"{len(tests) - broken} of {len(tests)} passed")
    sys.exit(1 if broken else 0)
