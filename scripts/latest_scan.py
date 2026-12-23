#!/usr/bin/env python3
# Copyright © 2026 Innoflow AI Inc.
"""Downloads the newest GMGSI longwave-infrared mosaic from NOAA's public AWS Open Data bucket (no account needed).
Usage: latest_scan.py <dest dir>  -> prints the path of the downloaded file."""
import datetime as dt
import re
import sys
import urllib.request
from pathlib import Path

BUCKET = "https://noaa-gmgsi-pds.s3.amazonaws.com"


def keys(prefix):
    with urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix={prefix}", timeout=60) as r:
        return re.findall(r"<Key>([^<]+\.nc)</Key>", r.read().decode())


now = dt.datetime.now(dt.timezone.utc)
found = []
for back in range(0, 6):                     # the newest scan is usually 40-60 minutes old
    t = now - dt.timedelta(hours=back)
    found += keys(t.strftime("GMGSI_LW/%Y/%m/%d/%H/"))
    if found:
        break
if not found:
    sys.exit("No GMGSI scan in the last 6 hours")
key = sorted(found)[-1]
dest = Path(sys.argv[1]) / key.rsplit("/", 1)[1]
dest.parent.mkdir(parents=True, exist_ok=True)
urllib.request.urlretrieve(f"{BUCKET}/{key}", dest)
print(dest)
