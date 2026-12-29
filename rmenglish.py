"""RM English residential for-sale scraper. Run with: .venv/bin/python rmenglish.py

The HTML is empty until the site's JavaScript runs, so we open the page in a real browser
(Playwright) and catch the response that holds all the listings.
"""
import json
import re
import sys

from playwright.sync_api import sync_playwright

from common import USER_AGENT, retry, run_site, step

URL = "https://rmenglish.co.uk/buy/residential"
TIMEOUT_MS = 60_000


def decode(node):
    """The site wraps its JSON: every value is {"t": type number, ...}. Turn it into normal Python."""
    kind = node.get("t")
    if kind in (0, 1):  # number, text
        return node["s"]
    if kind == 2:  # null, undefined, true, false
        return {2: True, 3: False}.get(node["s"])
    if kind == 9:  # list
        return [decode(item) for item in node["a"]]
    if kind in (10, 11):  # object
        return dict(zip(node["p"]["k"], [decode(value) for value in node["p"]["v"]]))
    return None  # other types (dates etc.) aren't needed


def open_page():
    """Return (the listings response as text, the total shown on the page)."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            pg = browser.new_context(user_agent=USER_AGENT).new_page()
            responses = []
            pg.on("response", lambda response: responses.append(response))
            main = pg.goto(URL, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            if main is None or not main.ok:
                raise ValueError(f"the page answered with status {main.status if main else 'nothing'}")
            # The page shows "Showing 75 properties" once the listings have loaded.
            pg.wait_for_function(r"() => /Showing [1-9]\d* propert/.test(document.body.innerText)", timeout=TIMEOUT_MS)
            total = int(re.search(r"Showing (\d+) propert", pg.inner_text("body")).group(1))
            for response in responses:
                if "_serverFn" in response.url and response.status == 200:
                    text = response.text()
                    if '"listings"' in text:
                        return text, total
            raise ValueError("no response with listings was found (site changed?)")
        finally:
            browser.close()


def parse_listing(listing):
    price = listing.get("priceValue")
    postcode = re.search(r"[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}$", listing.get("location") or "")
    return {
        "street_id": listing["id"],
        "address": listing["title"],
        "postcode": postcode.group() if postcode else "",
        "bedrooms": listing.get("beds"),
        "bathrooms": listing.get("baths"),
        "type": listing.get("category"),
        "price": f"{int(price):,}" if price else "POA",
        "status": listing.get("status"),
    }


def scrape(run):
    text, run.total = retry(open_page, "opening the page", tries=2)
    with step("reading the listings"):
        listings = decode(json.loads(text))["result"]["listings"]
    for number, listing in enumerate(listings, start=1):
        with run.step(f"listing {number}"):
            run.add(parse_listing(listing))


if __name__ == "__main__":
    sys.exit(run_site("rmenglish", scrape))
