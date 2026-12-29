"""Linley & Simpson for-sale scraper (Yorkshire). Run with: .venv/bin/python linley.py

Plain requests are enough: each page carries its 8 listings as JSON inside the HTML
(Next.js puts it in self.__next_f.push(...) scripts), plus nbHits = the site's total.
"""
import json
import re
import sys
import time

from common import get_page, run_site

URL = "https://www.linleyandsimpson.co.uk/property/for-sale/in-yorkshire/"


def read_results(html):
    """Return (listings, total, number of pages) from one page's HTML."""
    text = ""
    for chunk in re.findall(r'self\.__next_f\.push\((\[1,".*?"\])\)</script>', html, re.S):
        text += json.loads(chunk)[1]
    start = text.find('"hits":[')
    if start == -1:
        raise ValueError("the listings were not found in the page (site layout changed?)")
    start += len('"hits":')
    listings, length = json.JSONDecoder().raw_decode(text[start:])
    rest = text[start + length:]
    total = re.search(r'"nbHits":(\d+)', rest)
    pages = re.search(r'"nbPages":(\d+)', rest)
    if not total or not pages:
        raise ValueError("nbHits / nbPages were not found in the page (site layout changed?)")
    return listings, int(total.group(1)), int(pages.group(1))


def parse_listing(listing):
    price = listing.get("price")
    return {
        "street_id": listing["crm_id"],
        "address": listing["display_address"],
        "postcode": listing.get("post_code"),
        "bedrooms": listing.get("bedroom"),
        "bathrooms": listing.get("bathroom"),
        "type": listing.get("property_type"),
        "price": f"{int(price):,}" if price else "POA",
        "status": listing.get("status"),
    }


def scrape(run):
    page, pages = 1, 1  # pages is corrected after the first page
    while page <= pages:
        with run.step(f"page {page}"):
            html = get_page(URL if page == 1 else f"{URL}page-{page}/", f"page {page}")
            listings, run.total, pages = read_results(html)
            for number, listing in enumerate(listings, start=1):
                with run.step(f"page {page}, listing {number}"):
                    run.add(parse_listing(listing))
        if page % 10 == 0 or page == pages:
            print(f"Page {page}/{pages}: {len(run.rows)} rows so far")
        page += 1
        time.sleep(1.5)  # polite pause between requests


if __name__ == "__main__":
    sys.exit(run_site("linley", scrape))
