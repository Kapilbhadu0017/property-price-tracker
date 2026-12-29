"""Preston Baker for-sale scraper. Run with: .venv/bin/python preston.py"""
import json
import math
import sys
import time

from bs4 import BeautifulSoup

from common import get_page, run_site, step

URL = 'https://prestonbaker.co.uk/properties/for-sale'


def read_total(soup):
    """The site's own listing count, from the JSON-LD script in the page."""
    box = soup.find("script", type='application/ld+json')
    for item in json.loads(box.string):
        if item['@type'] == 'ItemList':
            return item['numberOfItems']
    return None


def parse_card(card):
    return {
        'street_id': card['href'].split('-')[-1],
        'address': card.select_one('[class*="__address"]').get_text(),
        'price': card.select_one('[class*="__price"]').get_text().replace('£', ''),
        'meta': card.select_one('[class*="__meta"]').get_text(),
        'status': card.select_one('[class*="__badge"]').get_text()
    }


def scrape(run):
    soup = BeautifulSoup(get_page(URL, "first page"), "html.parser")
    with step("first page, reading the total"):
        run.total = read_total(soup)
        pages = math.ceil(run.total/10)
    print('total', run.total, 'pages', pages)

    for n in range(1, pages+1):
        with run.step(f"page {n}"):
            soup = BeautifulSoup(get_page(f"{URL}?page={n}", f"page {n}"), "html.parser")
            cards = soup.find_all('a', class_="card")
            for number, card in enumerate(cards, start=1):
                with run.step(f"page {n}, card {number}"):
                    run.add(parse_card(card))
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(run_site("preston", scrape))
