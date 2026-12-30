"""The page Teach a coin: what has been chosen, and everything it shows as ready-made text. qml/TeachPanel.qml draws it.

Steps: currency -> value (or, for another one: code -> amount) -> photo; and list, the coins learnt. The machine
process only takes the photos (teach.py); the choosing is done here.
"""
import string
from decimal import Decimal

from PySide6.QtGui import QImage

from moneysort import library as lib
from moneysort.domain import circulation
from moneysort.domain.coins import format_amount
from moneysort.screen.pictures import Pictures
from moneysort.screen.text import coin, number

ERASE = "left"


def key(what, arg="", name="", sign="", chosen=False, on=True, bright=False):
    return {"what": what, "arg": str(arg), "name": name, "sign": sign, "chosen": chosen, "on": on, "bright": bright}


class TeachPage:
    def __init__(self):
        self.crops, self._crop = Pictures(), None
        self.reset(None)

    def reset(self, s):
        self.step, self.side = "currency", lib.SIDES[0]
        self.currency = self.value = self.code = self.typed = ""
        self.in_use = True
        self._forget_result(s)

    def _forget_result(self, s):
        """The answer about the last photo belongs to what was chosen then."""
        self._seen = s["result"]["n"] if s and s["result"] else 0

    def label(self):
        return lib.label_of(self.currency, self.value, self.in_use)

    def _choose(self, currency, value, in_use, s):
        self.currency, self.value, self.in_use = currency, value, in_use
        self.step, self.side = "photo", lib.SIDES[0]
        self._forget_result(s)

    def press(self, what, arg, s):
        """-> ("ask", question) or (command, arguments) to send, or None."""
        coins = (s and s["coins"]) or []
        if what == "currency":
            self.currency, self.step = arg, "value"
        elif what == "value":
            self._choose(self.currency, arg, True, s)
        elif what == "another":
            self.code, self.step = "", "code"
        elif what == "letter" and len(self.code) < 3:
            self.code += arg
        elif what == "erase":
            if self.step == "code":
                self.code = self.code[:-1]
            else:
                self.typed = self.typed[:-1]
        elif what == "codeDone" and len(self.code) == 3:
            self.currency, self.typed, self.in_use, self.step = self.code, "", False, "amount"
        elif what == "token":
            used = [int(Decimal(c["value"])) for c in coins if c["currency"] == lib.TOKEN]
            self._choose(lib.TOKEN, str(max(used, default=0) + 1), False, s)
        elif what == "digit" and len(self.typed) < 7 and not (arg == "." and "." in self.typed):
            self.typed = "0." if arg == "." and not self.typed else arg if self.typed == "0" and arg != "." else self.typed + arg
        elif what == "inUse":
            self.in_use = not self.in_use
        elif what == "amountDone" and self.typed and Decimal(self.typed) > 0:
            self._choose(self.currency, format(Decimal(self.typed).normalize(), "f"), self.in_use, s)
        elif what == "side" and arg in lib.SIDES:
            self.side = arg
            self._forget_result(s)
        elif what == "list":
            self.step = "list"
        elif what == "back":
            self.step = {"amount": "code"}.get(self.step, "currency")
            self._forget_result(s)
        elif what == "more" and int(arg) < len(coins):
            c = coins[int(arg)]
            self._choose(c["currency"], c["value"], c["in_use"], s)
        elif what == "delete" and int(arg) < len(coins):
            c = coins[int(arg)]
            return "ask", ("Delete the photos of this coin?", (c["title"], sum(c["sides"].values())), "Delete", "teach",
                           {"what": "forget", "currency": c["currency"], "value": c["value"], "in_use": c["in_use"]})
        elif what == "online":
            return "teach", {"what": "online", "on": not (s and s["online"])}
        elif what in ("photo", "undo") and self.step == "photo":
            return "teach", {"what": what, "currency": self.currency, "value": self.value, "in_use": self.in_use,
                             "side": self.side}
        elif what in ("keep", "discard"):
            return "teach", {"what": what}
        return None

    def view(self, s, crop, idle, camera, tr, lang):
        """`s` = the state of teach.py, `camera` = whether the camera works."""
        self._camera = camera
        if crop and crop is not self._crop:
            image = QImage()
            image.loadFromData(crop[1], "JPG")
            self.crops.image, self._crop = image, crop
        coins = (s and s["coins"]) or []
        out = {"step": self.step, "title": "", "keys": [], "typed": "", "back": tr("Back"), "photo": 0,
               "count": "", "advice": "", "problem": "", "waiting": False, "rows": [], "empty": "", "sides": [],
               "shoot": False, "undo": False, "ready": bool(s)}
        getattr(self, f"_view_{self.step}")(out, s, coins, idle, tr, lang)
        return out

    def _view_currency(self, out, s, coins, idle, tr, lang):
        out["title"] = tr("Which currency?")
        out["keys"] = [key("currency", c, c) for c in circulation.COINS] + [key("another", name=tr("Another"))]
        out["learnt"] = key("list", name=tr("Learnt coins ({0})").format(len(coins)), on=bool(s))
        out["online"] = key("online", name=tr("DeepSeek: on" if not s or s["online"] else "DeepSeek: off"), on=bool(s))

    def _view_value(self, out, s, coins, idle, tr, lang):
        out["title"] = tr("{0}: which value?").format(self.currency)
        values = sorted(circulation.COINS.get(self.currency, {}), key=Decimal)
        out["keys"] = [key("value", v, number(format_amount(v), lang)) for v in values]

    def _view_code(self, out, s, coins, idle, tr, lang):
        out["title"] = tr("Which code? {0}").format((self.code + "___")[:3])
        out["keys"] = [key("letter", c, c, on=len(self.code) < 3) for c in string.ascii_uppercase]
        out["keys"].append(key("erase", sign=ERASE, on=bool(self.code)))
        out["token"] = key("token", name=tr("Token"), on=bool(s))
        out["next"] = key("codeDone", name=tr("Next"), on=len(self.code) == 3, bright=True)

    def _view_amount(self, out, s, coins, idle, tr, lang):
        out["title"] = tr("{0}: which value?").format(self.currency)
        out["typed"] = (self.typed.replace(".", ",") if lang == "it" else self.typed) or "0"
        out["keys"] = [key("digit", d, d) for d in "123456789"] + [
            key("digit", ".", "," if lang == "it" else "."), key("digit", "0", "0"), key("erase", sign=ERASE)]
        out["inUse"] = key("inUse", name=tr("Still valid: yes" if self.in_use else "Still valid: no"))
        out["next"] = key("amountDone", name=tr("Next"), on=bool(self.typed) and Decimal(self.typed) > 0, bright=True)

    def _view_photo(self, out, s, coins, idle, tr, lang):
        label = self.label()
        out["title"] = coin(lib.title(label), lang)
        out["sides"] = [key("side", n, tr(f"Side {n}"), chosen=n == self.side) for n in lib.SIDES]
        mine = next((c for c in coins if (c["currency"], c["value"], c["in_use"]) == label), None)
        n = mine["sides"].get(self.side, 0) if mine else 0
        out["shoot"] = bool(s and idle and self._camera)
        out["undo"] = bool(s and idle) and [*label, self.side] in s["undo"]
        r = s and s["result"]
        if r and not (r["n"] > self._seen and r["label"] == list(label) and r["side"] == self.side):
            r = None
        if r and self._crop and self._crop[0] == r["n"]:
            out["photo"] = r["n"]
        out["count"] = (tr("Photos of this side: {0} of {1}").format(n, lib.PER_SIDE) if n <= lib.PER_SIDE else
                        tr("Photos of this side: {0}").format(n))
        if r and (r["why"] or r["other"]):
            why = [w[:1].lower() + w[1:] for w in map(tr, r["why"])]       # inside a sentence
            if r["other"]:
                why.append(tr("already learnt as {0}").format(coin(r["other"], lang)))
            out["waiting"] = r["waiting"] and bool(idle)
            if not r["kept"]:
                out["problem"] = f"{tr('Careful:' if r['waiting'] else 'Photo not kept:')} {'; '.join(why)}"
        if not out["problem"]:
            if n >= lib.PER_SIDE:
                out["advice"] = tr("This side is done.") + (
                    " " + tr("Now turn it over and choose side 2.") if self.side == "1" and not
                    (mine["sides"].get("2", 0) >= lib.PER_SIDE) else "")
            elif r and r["kept"]:
                out["advice"] = tr("Turn the coin by a sixth.")

    def _view_list(self, out, s, coins, idle, tr, lang):
        out["title"] = tr("Learnt coins")
        out["empty"] = "" if coins else tr("No coin learnt yet" if s and s["coins"] is not None else "One moment")
        out["rows"] = [{"name": coin(c["title"], lang),
                        "sides": "   ".join(tr("Side {0}: {1}").format(k, v) for k, v in sorted(c["sides"].items())),
                        "more": key("more", i, tr("More photos")), "delete": key("delete", i, tr("Delete"), on=bool(idle))}
                       for i, c in enumerate(coins)]
