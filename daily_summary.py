"""Ask an LLM (Groq) to sum up today's changes in 2-3 lines.

Run with: .venv/bin/python daily_summary.py   (after the scrapers have run)
"""
import os
import sys
from pathlib import Path

import requests

from common import SITES
from sheet_changes import build_changes

KEY_FILE = os.path.expanduser("~/.config/property-scraper/groq_key.txt")
URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-120b"


def todays_changes():
    """Return today's changes from all sites as plain text, one change per line."""
    lines = []
    for site in SITES.values():
        snapshots = sorted(Path(site["data_dir"]).glob("*.csv"))
        for row in build_changes(snapshots):
            day, change, address, old, new, listing_id = row
            lines.append(f"{site['name']} | {change} | {address} | old: {old} | new: {new}")
    return "\n".join(lines)


def ask_llm(changes):
    """Send the changes to the LLM and return its answer."""
    key = Path(KEY_FILE).read_text().strip()

    instructions = (
        "You get a list of today's changes on estate agents' websites in Yorkshire, UK. "
        "Each line is: estate agent | what happened | address | old value | new value. "
        "Prices are in pounds. "
        "Write a summary of 2 to 3 short sentences for an estate agent who wants to know what rivals did today. "
        "Start with the most important change. "
        "Use only the facts in the list. "
        "REMOVED only means the listing is gone from the website, so never say it was sold. "
        "Write plain text, no tables or bullet points."
    )

    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": changes},
        ],
    }
    response = requests.post(URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60)
    response.raise_for_status()
    answer = response.json()

    # The answer looks like this: {"choices": [{"message": {"content": "the text we want"}}]}
    return answer["choices"][0]["message"]["content"]


def main():
    changes = todays_changes()
    if not changes:
        print("Nothing changed today")
        return 0
    print("CHANGES SENT TO THE LLM:")
    print(changes)
    print("\nSUMMARY:")
    print(ask_llm(changes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
