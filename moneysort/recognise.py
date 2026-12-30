"""Ask an online vision model what a coin is.

A recogniser is anything with `identify(jpeg, diameter_mm) -> CoinId | None`. None = it looked and does not
know. Its confidence says little (wrong answers came with 0.99), so domain.coins.judge decides. It raises Offline when trying again later may work, and Refused when a person has to act (wrong key,
no credit). Only the close-up of the coin (and the same with its relief edges
drawn in red, see edges.py) and its diameter are sent. The key never appears in a message.

API: https://api-docs.deepseek.com/guides/vision (OpenAI-style chat completions, JSON output).
"""
import base64
import http.client
import json
import os
import ssl
import threading
import urllib.error
import urllib.request

from moneysort.domain.coins import parse_answer
from moneysort.edges import edges_jpeg

URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
# The same model through OpenRouter, for a network where DeepSeek's own address is blocked. The key decides: an
# OpenRouter key starts with "sk-or-". Only DeepSeek itself may answer there: the owner's own DeepSeek key is stored
# in OpenRouter ("bring your own key"), so the DeepSeek account pays. https://openrouter.ai/docs
ROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
ROUTER_MODEL = "deepseek/deepseek-v4.1-flash-1214"
CENTS_IN, CENTS_OUT = 30, 120   # US cents per million tokens at the dear hours (pricing page of the API, 2026-12): a ceiling
KEY_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "secrets", "deepseek.key")

PROMPT = """You identify coins for a counting machine. The photo shows one coin from above, either side, any country, \
any rotation. Use the text, numerals, portrait or emblem, metal colour and the measured diameter together.
The diameter is measured by a camera and can be off by about 1 mm.
First describe what you see, then identify. Answer with one json object and nothing else, its keys in this order:
{"metal": "yellow", "read": "20 EURO CENT", "known": true, "country": "Italy", "currency": "EUR", "amount": "0.20", "in_use": true, "confidence": 0.95}
- metal: "copper", "yellow", "silver", "bimetal, yellow centre" or "bimetal, silver centre".
- read: the letters and digits you can really read, "" if none. Never fill in what should be there.
- currency: ISO 4217 code of the coin (EUR, USD, RUB, CNY, JPY, GBP, ...). A coin from before a currency reform has the \
old code (ITL, DEM, SUR, TRL).
- amount: face value in the main unit, as a string. 20 euro cents is "0.20", a US quarter is "0.25", 5 roubles is "5", \
5 jiao is "0.5", 100 yen is "100".
- in_use: true if this very coin is still legal tender today. false if it was withdrawn or its currency was replaced, \
even when the currency code is still in use (an old round one pound coin). If you do not know, answer false.
- confidence: 0 to 1, how sure you are of both currency and amount.
The coin must fit its metal: EUR 0.01 to 0.05 are copper, EUR 0.10 to 0.50 yellow, EUR 1 and 2 bimetal.
Set "known" to false, and leave out what follows it, if neither the numeral nor the inscription is readable, if only a digit is readable and several countries are possible, if the metal does not fit, or if it is not a coin or is a token.
Never guess: a wrong answer makes the total wrong, "known": false only leaves the coin out of it."""

# said only when the second picture goes with the request
RED_NOTE = "The second photo is the same coin with its relief edges drawn in red; the red is not a colour of the coin."


class Offline(Exception):
    """No answer now; the same request may work later."""


class Refused(Exception):
    """The service will not answer until someone fixes something."""


def load_key(path=KEY_FILE):
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        try:
            with open(path) as f:
                key = f.read().strip()
        except OSError:
            pass
    if not key:
        raise Refused("no recognition key: save it in secrets/deepseek.key")
    return key


class DeepSeek:
    def __init__(self, key=None, model=None, timeout=30.0, thinking=False, url=None,
                 edges=lambda: True):
        self._key = key
        self.edges = edges                          # -> whether the red picture goes too (the setting red_edges)
        self.model, self.timeout, self.thinking, self.url = model, timeout, thinking, url
        self.tokens = {"in": 0, "out": 0}           # used since start, for a cost estimate
        self.last = threading.local()               # .cents = what the last question of this thread cost at most

    @staticmethod
    def _routed(key):
        return key.startswith("sk-or-")

    def body(self, jpeg, diameter_mm, routed=False):
        size = f"Measured diameter: {diameter_mm:.1f} mm." if diameter_mm else "Diameter not measured."
        red = edges_jpeg(jpeg) if self.edges() else None
        pictures = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(p).decode()}}
                    for p in (jpeg, red) if p]
        return {
            "model": self.model or (ROUTER_MODEL if routed else MODEL),
            "messages": [
                {"role": "system", "content": PROMPT + "\n" + RED_NOTE if red else PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": size + " Which coin is this? Answer in json."},
                    *pictures,
                ]}],
            "response_format": {"type": "json_object"},
            **({"reasoning": {"enabled": self.thinking}, "provider": {"only": ["deepseek"]}} if routed else
               {"thinking": {"type": "enabled" if self.thinking else "disabled"}}),
            "max_tokens": 4000 if self.thinking else 400,
        }

    def identify(self, jpeg, diameter_mm=None):
        self.last.cents = None
        key = self._key or load_key()
        routed = self._routed(key)
        url = self.url or (ROUTER_URL if routed else URL)
        req = urllib.request.Request(url, data=json.dumps(self.body(jpeg, diameter_mm, routed)).encode(), headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 401:
                raise Refused("the recognition key is not valid") from None
            if e.code == 402:
                raise Refused("the recognition account has no credit left") from None
            if e.code == 429 or e.code == 408 or e.code >= 500:
                raise Offline(f"recognition service busy ({e.code})") from None
            raise Refused(f"the recognition service rejected the request ({e.code})") from None
        except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as e:
            raise Offline(f"recognition service not reachable ({type(e).__name__})") from None
        try:
            choice = d["choices"][0]
            text, finish = choice["message"]["content"], choice.get("finish_reason")
        except (KeyError, IndexError, TypeError):
            raise Offline("recognition service sent an unreadable answer") from None
        usage = d.get("usage") or {}
        used = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
        self.tokens["in"] += used[0]
        self.tokens["out"] += used[1]
        self.last.cents = (used[0] * CENTS_IN + used[1] * CENTS_OUT) / 1e6 or None
        if finish == "insufficient_system_resource":
            raise Offline("recognition service busy")
        return parse_answer(text, min_confidence=0) if finish == "stop" else None
