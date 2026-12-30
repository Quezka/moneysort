"""Exchange rates against local fake sites: nothing goes to the internet."""
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

from moneysort.rates import Rates, parse_ecb, parse_italy

TODAY = date.today().isoformat()


def ecb(day=TODAY, **rates):
    """The European Central Bank's file, as downloaded on 2026-12-30."""
    cubes = "".join(f"<Cube currency='{c}' rate='{r}'/>" for c, r in rates.items())
    return ('<?xml version="1.0" encoding="UTF-8"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
            'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><gesmes:subject>Reference rates</gesmes:subject>'
            f"<Cube><Cube time='{day}'>{cubes}</Cube></Cube></gesmes:Envelope>").encode()


def italy(day=TODAY, **rates):
    return json.dumps({"resultsInfo": {"notice": "Foreign currency amount for 1 Euro."}, "latestRates": [
        {"country": "X", "currency": "x", "isoCode": c, "uicCode": "1", "eurRate": r, "usdRate": "1",
         "usdExchangeConventionCode": "C", "referenceDate": day} for c, r in rates.items()]}).encode()


class Site(BaseHTTPRequestHandler):
    pages, seen = {}, []

    def do_GET(self):
        Site.seen.append((self.path, dict(self.headers)))
        status, body = Site.pages[self.path]
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class RatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "data", "rates.json")
        Site.seen, Site.pages = [], {"/ecb": (200, ecb(USD="1.0662", GBP="0.83415")),
                                     "/italy": (200, italy(USD="9", EUR="1", UAH="48.1496", RUB="N.A."))}

    def make(self):
        at = f"http://127.0.0.1:{self.srv.server_port}"
        return Rates(self.path, (("ecb", at + "/ecb", parse_ecb), ("italy", at + "/italy", parse_italy)), timeout=2)

    def value(self, r, *no_value, **amounts):
        return r.euro({c: Decimal(a) for c, a in amounts.items()}, no_value)

    def test_the_ecb_first_then_the_bank_of_italy(self):
        r = self.make()
        r.download()
        self.assertEqual([r.rate(c) for c in ("USD", "UAH", "RUB", "EUR")],
                         [(Decimal("1.0662"), TODAY), (Decimal("48.1496"), TODAY), None, None])
        e = self.value(r, EUR="2", USD="0.91", RUB="5")
        self.assertEqual(e, {"total": "2.85", "by_currency": {"EUR": "2.00", "USD": "0.85"}, "missing": ["RUB"],
                             "date": TODAY, "old": False})

    def test_each_site_is_asked_once_a_day_and_told_nothing(self):
        self.make().download()
        self.make().download()                              # also after a restart
        self.assertEqual([p for p, _ in Site.seen], ["/ecb", "/italy"])
        for _, head in Site.seen:
            self.assertEqual((head["User-Agent"], set(head) - {"Host", "Connection", "Accept-Encoding"}),
                             ("Mozilla/5.0 (compatible)", {"User-Agent", "Accept"}))

    def test_a_site_in_trouble_changes_nothing(self):
        self.make().download()
        with open(self.path) as f:
            saved = json.load(f)
        for d in saved.values():
            d["got"] = "2026-01-01"
        with open(self.path, "w") as f:
            json.dump(saved, f)
        for page in ((500, b""), (200, b"<html>"), (200, b"{}"), (200, ecb()), (302, b"")):
            Site.pages, Site.seen = {"/ecb": page, "/italy": page, "/elsewhere": (200, ecb(USD="7"))}, []
            r = self.make()
            r.download()
            r.download()                                    # not again before an hour
            self.assertEqual(([p for p, _ in Site.seen], r.rate("USD")[0]), (["/ecb", "/italy"], Decimal("1.0662")), page)

    def test_switched_off_asks_nobody(self):
        r, stop, on = self.make(), threading.Event(), []
        th = threading.Thread(target=r.keep_fresh, args=(lambda: bool(on), stop), daemon=True)
        th.start()
        time.sleep(0.1)
        stop.set()
        th.join(5)
        self.assertEqual((th.is_alive(), Site.seen, os.path.exists(self.path)), (False, [], False))

    def test_a_typed_rate_is_kept_until_a_newer_one(self):
        r = self.make()
        r.save("RUB", "93,5")
        r.save("USD", "2")
        self.assertEqual(self.make().rate("RUB"), (Decimal("93.5"), TODAY))
        r.download()
        self.assertEqual(r.rate("USD")[0], 2)
        r._v["typed"]["rates"]["USD"][1] = "2026-01-01"
        self.assertEqual(r.rate("USD")[0], Decimal("1.0662"))
        for c, v in (("EUR", "1"), ("rub", "1"), (None, "1"), ("RUB", "0"), ("RUB", "-1"), ("RUB", "NaN"), ("RUB", "x"),
                     ("RUB", None), ("RUB", True)):
            with self.assertRaises(ValueError, msg=(c, v)):
                r.save(c, v)

    def test_old_rates_are_used_and_said_to_be_old(self):
        for days, old in ((6, False), (30, True)):
            day = (date.today() - timedelta(days)).isoformat()
            r = self.make()
            r._store("ecb", parse_ecb(ecb(day, USD="2")))
            e = self.value(r, USD="1")
            self.assertEqual((e["total"], e["date"], e["old"]), ("0.50", day, old))

    def test_nothing_is_pretended(self):
        r = self.make()
        none = {"by_currency": {}, "missing": [], "date": None, "old": False}
        self.assertEqual(self.value(r), {**none, "total": "0.00"})
        self.assertEqual(self.value(r, USD="1"), {**none, "total": None, "missing": ["USD"]})
        self.assertEqual(self.value(r, "GBP"), {**none, "total": None, "missing": ["GBP"]})
        r.save("GBP", "0.8")                                # one coin in use, one withdrawn
        self.assertEqual(self.value(r, "GBP", GBP="1"),
                         {"total": "1.25", "by_currency": {"GBP": "1.25"}, "missing": ["GBP"], "date": TODAY, "old": False})

    def test_a_damaged_file_does_not_stop_the_machine(self):
        self.make().save("RUB", "90")
        for junk in ("", "[]", '{"ecb": 3}', '{"ecb": {"got": "x", "rates": {}}}'):
            with open(self.path, "w") as f:
                f.write(junk)
            self.assertIsNone(self.make().rate("RUB"), junk)


if __name__ == "__main__":
    unittest.main()
