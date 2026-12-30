"""Build a fixed, auditable US stock panel from public bulk sources.

Uses the standard library only. Never extracts third-party paths to disk.
Normal play uses the prebuilt panel and does not run this module.
"""
import argparse
import csv
import hashlib
import io
import json
import math
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


DATA = Path(__file__).resolve().parent / "data"
START = "2007-01-03"
END = "2017-11-10"
POOL_SIZE = 240
POOL_SEED = "anonymous-us-2007-v1"
PRICES = "https://www.kaggle.com/api/v1/datasets/download/borismarjanovic/price-volume-data-for-all-us-stocks-etfs"
COMMIT = "6dbde3d1160add8a45ce407d226929854229f8c9"
BASE = f"https://raw.githubusercontent.com/fja05680/sp500/{COMMIT}/"
SOURCES = {
    "prices": (PRICES, "d9317c8fb2d63b9b00db5f933b6c9639d2bf7ea3b918169bb5cec5903dce85a1"),
    "intervals": (BASE + "S%26P%20500%20Ticker%20Intervals.csv",
                  "d07aeb03c410cf039c2e08ed640a467bbb39488a0cc916a31b9865d3aa6f6aff"),
    "changes": (BASE + "inputs/sp500_changes.csv",
                "0ae3863c8e10aa317055adc2ea33ef05c187d5880d5ce35ae4318f584fd162f6"),
    "license": (BASE + "LICENSE",
                "a0a71da320f7c856f189569ddb5c46a576cf02caae28ead6c40a27c0de006992"),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(test, message):
    if not test:
        raise ValueError(message)


def fetch(name, local=None):
    url, expected = SOURCES[name]
    cap = 520_000_000 if name == "prices" else 5_000_000
    out = io.BytesIO()
    with (local.open("rb") if local else urlopen(url, timeout=120)) as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            require(out.tell() + len(block) <= cap, name + " larger than expected")
            out.write(block)
    require(digest(out.getbuffer()) == expected, f"{name} differs from pinned data")
    out.seek(0)
    return out


def table(data):
    return csv.DictReader(io.StringIO(data.getvalue().decode("utf-8-sig")))


def read_rows(z, symbol):
    name = f"Stocks/{symbol.lower()}.us.txt"
    try:
        raw = z.read(name)
    except KeyError:
        return None
    if not raw:
        return []
    lines = raw.decode("ascii").splitlines()
    require(lines[0] == "Date,Open,High,Low,Close,Volume,OpenInt", name)
    return [line.split(",") for line in lines[1:] if START <= line[:10] <= END]


def close_series(rows):
    prices = []
    for row in rows:
        if len(row) != 7:
            return None
        try:
            op, high, low, close = map(float, row[1:5])
        except ValueError:
            return None
        if not (0 < low <= op <= high and low <= close <= high and math.isfinite(high)):
            return None
        prices.append(close)
    return prices


def build(prices, intervals, changes, license_file, folder=DATA):
    sources = dict(prices=prices, intervals=intervals, changes=changes, license=license_file)
    for key, source in sources.items():
        require(digest(source.getbuffer()) == SOURCES[key][1], f"unverified source: {key}")
    active = {r["ticker"] for r in table(intervals) if r["start_date"] <= START
              and (not r["end_date"] or START < r["end_date"])}
    # A lower market cap need not break ticker continuity. Retain such exits.
    irregular = {r["ticker"] for r in table(changes)
                 if START < r["date"] <= END and r["action"] == "remove"
                 and r["reason"] != "market cap"}
    eligible = {}
    excluded = Counter()
    zero_volumes = {}
    with ZipFile(prices) as z:
        refs = [[r[0] for r in read_rows(z, s)] for s in ("AAPL", "MSFT", "JNJ")]
        dates = refs[0]
        require(dates == refs[1] == refs[2] == sorted(set(dates)), "calendar mismatch")
        require(all(date.fromisoformat(d).weekday() < 5 for d in dates), "weekend date")
        require(len(dates) == 2736 and dates[0] == START and dates[-1] == END, "calendar range")
        for symbol in sorted(active):
            rows = read_rows(z, symbol)
            if rows is None:
                excluded["absent"] += 1
                continue
            if [r[0] for r in rows] != dates:
                excluded["calendarMismatch"] += 1
                continue
            closes = close_series(rows)
            if closes is None:
                excluded["badOhlc"] += 1
                continue
            if symbol in irregular:
                excluded["ambiguousTickerContinuity"] += 1
                continue
            zero_volumes[symbol] = [r[0] for r in rows if float(r[5]) <= 0]
            eligible[symbol] = closes
    require(len(eligible) >= POOL_SIZE, "insufficient valid equities")
    ranked = sorted(eligible, key=lambda s: digest(f"{POOL_SEED}/{s}".encode("ascii")))
    sample = sorted(ranked[:POOL_SIZE])
    stocks = [{"symbol": s, "close": eligible[s]} for s in sample]
    require(len(set(tuple(s["close"]) for s in stocks)) == POOL_SIZE, "duplicate path")
    panel = {"version": 1, "dates": dates, "stocks": stocks}
    payload = (json.dumps(panel, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
    info = {
        "series": "US listed equities, adjusted close per dataset author",
        "sourceVersion": 3,
        "sources": {k: {"url": u, "sha256": h} for k, (u, h) in SOURCES.items()},
        "historySha256": digest(payload), "poolSeed": POOL_SEED, "first": START, "last": END,
        "initialCount": len(active), "excluded": dict(excluded), "eligible": len(eligible),
        "sample": len(sample), "sessions": len(dates), "closes": len(sample) * len(dates),
        "sessionsByYear": dict(Counter(d[:4] for d in dates)),
        "sourceZeroVolumeBySession": dict(sorted(Counter(
            d for s in sample for d in zero_volumes[s]).items())),
        "sampleMarketCapExits": len({r["ticker"] for r in table(changes)
                                      if r["ticker"] in sample and r["action"] == "remove"
                                      and START < r["date"] <= END and r["reason"] == "market cap"}),
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "history.json").write_bytes(payload)
    (folder / "provenance.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    (folder / "MIT-sp500.txt").write_bytes(license_file.getvalue())
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, help="reuse a verified local copy of the Kaggle ZIP")
    parser.add_argument("--output", type=Path, default=DATA,
                        help="folder for history.json, provenance.json and MIT-sp500.txt")
    args = parser.parse_args()
    metadata = build(fetch("prices", args.zip), fetch("intervals"), fetch("changes"),
                     fetch("license"), args.output)
    print(json.dumps(metadata, indent=2))
