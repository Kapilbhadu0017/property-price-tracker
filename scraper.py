"""Redmove for-sale scraper (Playwright version).

Run with:  .venv/bin/python scraper.py   (daily: ./run_daily.sh, started by a systemd timer)

Page 1: the listings are already inside the HTML (embedded JSON), so we read that.
Page 2+: the site's own JavaScript fetches the listings after the page opens.
We open the page like a normal visitor and catch that response.
"""
import json
import sys
import time

from playwright.sync_api import sync_playwright

from common import retry, run_site

LIST_URL = "https://www.redmove.co.uk/properties-for-sale"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT_MS = 120_000  # the site can be slow (we saw 40+ seconds per request)


def read_embedded_seed(pg) -> dict:
    """Page 1: find the seed (inside the embedded JSON) whose items have 'salesListing'."""
    raw = pg.locator('script[data-page="app"]').inner_text()
    seeds = json.loads(raw)["props"]["sectionSeeds"]
    for seed in seeds.values():
        items = seed.get("data") if isinstance(seed, dict) else None
        if items and "salesListing" in items[0]:
            return seed
    raise ValueError("the listings were not found in the page (site layout changed?)")


def fetch_page(pg, page: int) -> dict:
    """Return a dict with 'data' (list of listings) and 'last_page' / 'total'."""
    url = LIST_URL if page == 1 else f"{LIST_URL}?page={page}"
    if page == 1:
        pg.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
        return read_embedded_seed(pg)
    # Start waiting for the site's own listing request BEFORE opening the page.
    with pg.expect_response(
        lambda r: "property-feed" in r.url and r.status == 200, timeout=TIMEOUT_MS
    ) as resp_info:
        pg.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
    payload = resp_info.value.json()
    if payload.get("current_page") != page:
        raise ValueError(f"got page {payload.get('current_page')} instead of {page}")
    return payload


def parse_listing(listing: dict) -> dict:
    """Turn one raw listing into a flat row. .get() so a missing field gives None, not a crash."""
    sales = listing.get("salesListing") or {}
    address = listing.get("address") or {}
    return {
        "street_id": listing.get("streetId"),
        "address": listing.get("publicAddress"),
        "postcode": address.get("postcode"),
        "bedrooms": listing.get("bedrooms"),
        "bathrooms": listing.get("bathrooms"),
        "type": listing.get("type"),
        "price": sales.get("price"),
        "status": sales.get("status"),
    }


def scrape_all(run) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        pg = browser.new_context(user_agent=USER_AGENT).new_page()
        page, last_page = 1, 1  # last_page is corrected after the first response
        while page <= last_page:
            with run.step(f"page {page}"):
                result = retry(lambda: fetch_page(pg, page), f"page {page}", tries=2)
                last_page = result.get("last_page", last_page)
                run.total = result.get("total", run.total)
                for number, listing in enumerate(result["data"], start=1):
                    with run.step(f"page {page}, listing {number}"):
                        run.add(parse_listing(listing))
            print(f"Page {page}/{last_page}: {len(run.rows)} rows so far")
            page += 1
            time.sleep(1)  # polite pause between requests
        browser.close()


def is_for_sale(row):
    """Since 12-17 the site also lists finished (completed) sales. Those have no status."""
    return bool(row["status"])


if __name__ == "__main__":
    sys.exit(run_site("redmove", scrape_all, keep=is_for_sale))
