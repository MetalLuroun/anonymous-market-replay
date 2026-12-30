"""Offline blind-sampling proof. No game, web server or client dependency."""
import argparse
import hashlib
import json
import math
import random
import secrets
from functools import lru_cache
from pathlib import Path


DATA = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def _load():
    raw = (DATA / "history.json").read_bytes()
    info = json.loads((DATA / "provenance.json").read_text(encoding="utf-8"))
    if hashlib.sha256(raw).hexdigest() != info["historySha256"]:
        raise ValueError("history.json does not match provenance.json")
    panel = json.loads(raw)
    dates = panel["dates"]
    stocks = panel["stocks"]
    if panel["version"] != 1 or len(dates) != info["sessions"] or sorted(set(dates)) != dates:
        raise ValueError("invalid dates")
    if len(stocks) != info["sample"] or len({s["symbol"] for s in stocks}) != len(stocks):
        raise ValueError("invalid stock pool")
    for stock in stocks:
        if len(stock["close"]) != len(dates) or not all(
                math.isfinite(x) and x > 0 for x in stock["close"]):
            raise ValueError("invalid price series")
    return dates, stocks


class Replay:
    """One day-zero quote, then 'days' forward steps. Only snapshot() is public in play."""
    def __init__(self, count=None, days=252, lookback=20, *, seed=None):
        self._seed = secrets.token_hex(16) if seed is None else str(seed)
        rng = random.Random(self._seed)
        # Draw the size in every case so an audit can replay an originally random count.
        drawn_count = rng.randint(10, 20)
        count = drawn_count if count is None else count
        dates, stocks = _load()
        if not all(type(n) is int for n in (count, days, lookback)) or not 10 <= count <= 20:
            raise ValueError("count must be 10–20 and parameters must be integers")
        if days < 1 or lookback < 0 or days + lookback >= len(dates):
            raise ValueError("insufficient history for this window")
        self._start = rng.randrange(lookback, len(dates) - days)
        self._basket = {f"S{i:02d}": s for i, s in enumerate(rng.sample(stocks, count), 1)}
        self.day, self.days, self.lookback = 0, days, lookback

    @property
    def finished(self):
        return self.day == self.days

    def snapshot(self):
        visible = []
        for key, item in self._basket.items():
            close = item["close"]
            base = close[self._start]
            values = close[self._start - self.lookback:self._start + self.day + 1]
            prices = [round(100 * (price / base), 4) for price in values]
            visible.append({"id": key, "price": prices[-1], "history": prices})
        return {"day": self.day, "days": self.days, "lookback": self.lookback,
                "finished": self.finished, "stocks": visible}

    def advance(self, n=1):
        if type(n) is not int or n < 1 or n + self.day > self.days:
            raise ValueError("advance must stay within the remaining trading days")
        self.day += n
        return self.snapshot()

    def reveal(self):
        if not self.finished:
            raise RuntimeError("mapping is unavailable until the final day")
        dates, _ = _load()
        return {"startDate": dates[self._start], "endDate": dates[self._start + self.day],
                "seed": self._seed, "lookback": self.lookback, "days": self.days,
                "stocks": [{"id": key, "symbol": s["symbol"]} for key, s in self._basket.items()]}


def check():
    if not __debug__:
        raise RuntimeError("run checks without -O")
    dates, pool = _load()
    symbols = set()
    seen = 0
    for count in range(10, 21):
        for length in (1, 21, 252, 756, 1260):
            for i in range(4):
                opts = dict(count=count, days=length, lookback=i * 7, seed=f"{count}-{length}-{i}")
                r = Replay(**opts)
                first = r.snapshot()
                assert first == Replay(**opts).snapshot()
                assert set(first) == {"day", "days", "lookback", "finished", "stocks"}
                assert all(set(s) == {"id", "price", "history"} and s["price"] == 100
                           and len(s["history"]) == r.lookback + 1 for s in first["stocks"])
                try:
                    r.reveal()
                except RuntimeError:
                    pass
                else:
                    raise AssertionError("early reveal")
                last = r.advance(length)
                audit = r.reveal()
                assert len({s["symbol"] for s in audit["stocks"]}) == count == len(last["stocks"])
                j = dates.index(audit["startDate"])
                assert dates[j + length] == audit["endDate"]
                for previous, visible, mapping in zip(first["stocks"], last["stocks"], audit["stocks"]):
                    symbols.add(mapping["symbol"])
                    assert previous["id"] == visible["id"] == mapping["id"]
                    assert visible["history"][:r.lookback + 1] == previous["history"]
                    raw = r._basket[visible["id"]]["close"]
                    assert visible["price"] == round(100 * (raw[j + length] / raw[j]), 4)
                seen += 1
    print(f"OK: {seen} window checks, {len(symbols)}/{len(pool)} distinct stocks, {len(dates)} dates")
    r = Replay(days=756, seed="replay-audit")
    initial = r.snapshot()
    for _ in range(756):
        step = r.advance()
        assert all(s["history"] == next_s["history"][:-1]
                   for s, next_s in zip(initial["stocks"], step["stocks"]))
        initial = step
    audit = r.reveal()
    copy = Replay(len(audit["stocks"]), days=756, seed=audit["seed"])
    assert copy.advance(756) == initial and copy.reveal() == audit
    test = Replay(days=756, seed="future-mutation")
    before = test.advance(200)
    index = test._start + test.day + 1
    test._basket = {k: dict(row, close=row["close"][:index] + [789] * (len(dates) - index))
                    for k, row in test._basket.items()}
    assert test.snapshot() == before
    print("OK: 756 consecutive steps, final replay and future-price mutation")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    cli.add_argument("--count", type=int)
    cli.add_argument("--days", type=int, default=252)
    cli.add_argument("--lookback", type=int, default=20)
    cli.add_argument("--seed", help="fixed replay for testing only")
    args = cli.parse_args()
    if args.check:
        check()
    else:
        print(json.dumps(Replay(args.count, args.days, args.lookback, seed=args.seed).snapshot()))
