# Property price tracker

Checks the websites of 4 estate agents in Yorkshire (UK) every day and writes what changed to a Google Sheet: new listings, removed listings, price changes and status changes (for example For Sale → Sold STC).

The idea: an estate agent opens one Sheet in the morning and sees what rival agencies did.

## Example of the output

Real rows from the change log, December 2026:

| date | change | address | old | new |
|---|---|---|---|---|
| 2026-12-10 | STATUS | Stockton Lane, York, YO31 | For Sale | Sold STC |
| 2026-12-13 | STATUS | Anthea Drive, York, YO31 | Sold STC | For Sale |
| 2026-12-23 | PRICE DROP | HD5 Portfolio, Huddersfield, West Yorkshire, HD5 | 1100000 | 900000 |

The AI summary for 29 December 2026:

> Redmove removed its £325,000 listing on Layerthorpe, York (YO31). Linley & Simpson reduced the price of Magellan House, Armouries Way, Leeds (LS10) from £200,000 to £190,000.

The LLM only gets the list of changes, and it's told to use only those facts and never to call a removed listing "sold".

## How it works

```
4 websites  →  dated CSV snapshot per site  →  compare with the previous one  →  Google Sheet
```

Each site needed a different way to read it:

| File | Site | How the listings are read |
|---|---|---|
| `scraper.py` | Redmove | Playwright: JSON inside the first page, then the site's own data responses |
| `preston.py` | Preston Baker | requests + BeautifulSoup on plain HTML cards |
| `linley.py` | Linley & Simpson | requests, JSON inside the HTML |
| `rmenglish.py` | RM English | Playwright, because the page is empty until its JavaScript runs |

The rest is shared:

- `common.py`: retries, checks, saving, error reports
- `compare.py`: compares two snapshots
- `sheet_changes.py`: fills the Google Sheet
- `daily_summary.py`: sends the day's changes to an LLM (Groq API) and prints a 2-3 sentence summary
- `run_daily.sh`: runs the scrapers and the Sheet upload in order
- `test_errors.py`: breaks things on purpose and checks the report

## What happens when something breaks

- Every run compares the number of listings it got with the number the site says it has. The result (`OK`, `Missing 3`, `ERROR`...) goes to a Health tab, with the place where it broke.
- If a scrape is incomplete, the listings it didn't reach keep their old data, so a bad connection doesn't create fake "REMOVED" rows.
- If a site is redesigned and fields come back blank, nothing is saved and the error is reported.
- One broken site doesn't stop the others. Later runs on the same day retry only what failed.

### A bug I fixed: every change appeared twice

Running the upload twice wrote every change to the Sheet twice. Now each change has a key (date, type of change, listing ID), and a row is added only if its key isn't in the Sheet yet. To test it, I deleted one row and ran it again: it added exactly that one.

## Run it yourself

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

python preston.py      # scrape one site into data_preston/
python test_errors.py  # tests, no internet or Google account needed
```

For the Google Sheet:

1. Create a Google service account and save its key as `~/.config/property-scraper/service_account.json`.
2. Share your Sheet with the service account's email address.
3. Put the Sheet's ID in `~/.config/property-scraper/sheet_id.txt`.
4. Run `python sheet_changes.py`, or `./run_daily.sh` for everything.

For the AI summary, save a Groq API key as `~/.config/property-scraper/groq_key.txt` and run `python daily_summary.py`.

On my laptop a systemd user timer starts `run_daily.sh`.

## Rules it follows

Public pages only, no logins, and pauses between pages. I checked each site's robots.txt and looked for terms that forbid scraping before adding it. The scraped data itself isn't in this repo.

## Who wrote what

I'm Kapil, a BCA student from India. I built this to learn real-world scraping, with Claude Code as my coding partner. I wrote the first version of the Redmove scraper, the Preston Baker scraper, and the first version of the Google Sheet upload with its separate tabs and the duplicate check. Claude Code wrote the comparison, then finished the project with me: Playwright for Redmove, the shared error handling, the tests, the other two sites and most of the AI summary.
