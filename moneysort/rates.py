"""What the coins are worth in euro.

A rate is how many units of a currency one euro buys, as both sites write it. It comes from the European Central
Bank, from the Bank of Italy (many more currencies) or is typed in by hand; the newest one is used, and all are kept
in data/rates.json with their date. The sites are asked by a thread of their own, each at most once a day, so
counting never waits. Neither gives a rate for the rouble (checked on 2026-12-30): it has to be typed in.

    https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
    https://tassidicambio.bancaditalia.it/terzevalute-wf-ui-web/assets/files/Operating_Instructions.pdf
"""
import json
import logging
import os
import re
import threading
import time
import urllib.request
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from xml.etree import ElementTree

from moneysort.events import Silent
from moneysort.settings import DATA

log = logging.getLogger("moneysort.rates")

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
ITALY = "https://tassidicambio.bancaditalia.it/terzevalute-wf-web/rest/v1.0/latestRates?lang=en"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible)", "Accept": "application/json, text/xml"}
MAX_BYTES = 2_000_000
OLD_DAYS = 7                 # the longest holiday without new rates is 5 days
RETRY_S = 3600.0             # after a site did not answer
CENT = Decimal("0.01")


def check(currency, value):
    """(code, exact rate), or ValueError."""
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency) or currency == "EUR":
        raise ValueError("no such currency")
    try:
        v = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError("the rate must be a number") from None
    if not v.is_finite() or not Decimal("1e-6") <= v <= Decimal("1e12"):
        raise ValueError("the rate must be a number")
    return currency, v


def _collect(found):
    """{currency: [rate, date]} from (currency, rate, date) texts; those without a rate ("N.A.") are left out."""
    out = {}
    for currency, value, day in found:
        try:
            c, v = check(currency, value)
            out[c] = [str(v), date.fromisoformat(day).isoformat()]
        except (ValueError, TypeError):
            continue
    if not out:
        raise ValueError("no rates in the answer")
    return out


def parse_ecb(raw):
    return _collect((c.get("currency"), c.get("rate"), day.get("time"))
                    for day in ElementTree.fromstring(raw).iterfind(".//{*}Cube[@time]") for c in day)


def parse_italy(raw):
    return _collect((r["isoCode"], r["eurRate"], r["referenceDate"]) for r in json.loads(raw)["latestRates"])


class _StayThere(urllib.request.HTTPRedirectHandler):
    """Never follow a site to another address: only these two have been agreed."""

    def redirect_request(self, *_):
        return None


class Rates:
    SITES = (("ecb", ECB, parse_ecb), ("italy", ITALY, parse_italy))
    ORDER = ("typed", "ecb", "italy")               # which one wins when the dates are the same

    def __init__(self, path=os.path.join(DATA, "rates.json"), sites=SITES, timeout=20.0):
        self.path, self.sites, self.timeout = path, sites, timeout
        self._lock = threading.Lock()               # held while writing only: reading never waits
        self.events = Silent()
        self._retry = {}                            # site -> when it may be asked again
        self._v = {}                                # source -> {"got": day, "rates": {currency: [rate, date]}}
        try:
            with open(path) as f:
                for source, d in json.load(f).items():
                    if source in self.ORDER:
                        self._v[source] = {"got": str(d["got"]),
                                           "rates": _collect((c, *r) for c, r in d["rates"].items())}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("saved rates not readable: %s", e)       # the count matters more

    def _store(self, source, rates):
        with self._lock:
            old = self._v.get(source, {"rates": {}})["rates"]    # a currency no longer published keeps its last rate
            new = {**self._v, source: {"got": date.today().isoformat(), "rates": {**old, **rates}}}
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path + ".tmp", "w") as f:
                json.dump(new, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(self.path + ".tmp", self.path)
            self._v = new

    def save(self, currency, value):
        """A rate typed in by hand, dated today."""
        c, v = check(currency, value)
        self._store("typed", {c: [str(v), date.today().isoformat()]})

    # --- download -----------------------------------------------------------
    def download(self, allowed=lambda: True):
        """Ask each site that has not answered today. Never raises."""
        for source, url, parse in self.sites:
            if not allowed():
                return
            if (self._v.get(source, {}).get("got") == date.today().isoformat()
                    or time.monotonic() < self._retry.get(source, 0)):
                continue
            try:
                opener = urllib.request.build_opener(_StayThere)
                with opener.open(urllib.request.Request(url, headers=HEADERS), timeout=self.timeout) as r:
                    rates = parse(r.read(MAX_BYTES))
                if allowed():
                    self._store(source, rates)
                    log.info("%d rates from %s", len(rates), source)
                    self.events.add("rates_loaded", number=len(rates), site=source)
            except Exception as e:                      # whatever the site sends, the machine goes on
                self._retry[source] = time.monotonic() + RETRY_S
                log.warning("no rates from %s: %s", source, e)
                self.events.add("rates_failed", site=source, why=str(e) or type(e).__name__)

    def keep_fresh(self, allowed, stop):
        """Body of the download thread, until the event `stop`."""
        while not stop.is_set():
            self.download(lambda: allowed() and not stop.is_set())
            stop.wait(30)

    # --- value --------------------------------------------------------------
    def rate(self, currency):
        """(units per euro, date) or None."""
        found = [(r[1], -i, r[0]) for i, s in enumerate(self.ORDER)
                 if (r := self._v.get(s, {"rates": {}})["rates"].get(currency))]
        if not found:
            return None
        day, _, value = max(found)
        return Decimal(value), day

    def euro(self, amounts, no_value=()):
        """The value of {currency: amount}. `no_value`: currencies with coins that can no longer be exchanged.

        `total` covers only what has a value; `missing` names the currencies with coins left out of it. `date` is
        the oldest of the rates used, None if none was needed.
        """
        by, missing, days = {}, set(no_value), []
        for c, amount in amounts.items():
            if c == "EUR":
                by[c] = amount
            elif r := self.rate(c):
                by[c] = amount / r[0]
                days.append(r[1])
            else:
                missing.add(c)
        cents = lambda v: str(v.quantize(CENT, ROUND_HALF_UP))      # noqa: E731
        day = min(days, default=None)
        return {"total": cents(sum(by.values(), Decimal(0))) if by or not missing else None,
                "by_currency": {c: cents(v) for c, v in sorted(by.items())}, "missing": sorted(missing), "date": day,
                "old": day is not None and (date.today() - date.fromisoformat(day)).days > OLD_DAYS}
