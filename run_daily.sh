#!/bin/bash
cd "$(dirname "$(readlink -f "$0")")" || exit 1  # the folder this script is in
source .venv/bin/activate || exit 1

# The timer starts this at 10:00, 13:00, 16:00, 19:00 and 22:00. --if-needed skips a site that is
# already OK today, so the later runs only retry what broke.

# Wait for the internet before scraping (added 12-12).
# After the laptop wakes up, Wi-Fi can take a minute to connect.
# Try up to 20 times, 30 seconds apart (= 10 minutes max).
for try in $(seq 1 20); do
    if curl --silent --head --max-time 10 https://www.google.com/generate_204 > /dev/null; then
        echo "Internet OK (try $try)"
        break
    fi
    echo "No internet yet (try $try of 20), waiting 30 seconds..."
    sleep 30
done
# If it is still offline after 10 minutes, we run anyway:
# each scraper then writes an ERROR row to its health file, so the failure is recorded.

# Run one script. If it fails or hangs (20 min limit), remember its name and carry on.
failed=""
run() {
    echo "=== $1"
    timeout 20m python "$@"
    code=$?
    if [ $code -ne 0 ]; then
        echo "FAILED: $1 (exit code $code)"
        failed="$failed $1"
    fi
}

run scraper.py --if-needed    # Redmove
run preston.py --if-needed
run linley.py --if-needed
run rmenglish.py --if-needed
run sheet_changes.py          # uploads all sites, must be last

if [ -n "$failed" ]; then
    echo "BROKEN TODAY:$failed (details: Overview tab, errors.log)"
    notify-send -u critical "Property scraper: something broke" "$failed. It tries again at the next run (every 3 hours until 22:00). Details: Overview tab" || true
    exit 1
fi
echo "All good"
