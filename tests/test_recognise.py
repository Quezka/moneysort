"""The DeepSeek client against a local fake server: no real request, no key needed."""
import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import cv2
import numpy as np

from moneysort import recognise
from moneysort.edges import edges_jpeg
from moneysort.recognise import DeepSeek, Offline, Refused
from moneysort.settings import DEFAULTS

KEY = "sk-very-secret"


def photo():
    img = np.full((200, 200, 3), 120, np.uint8)
    cv2.putText(img, "5", (60, 140), cv2.FONT_HERSHEY_SIMPLEX, 4, (180, 180, 180), 9)
    return cv2.imencode(".jpg", img)[1].tobytes()


class Fake(BaseHTTPRequestHandler):
    status, reply, seen = 200, b"", None

    def do_POST(self):
        Fake.seen = (dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(Fake.status)
        self.end_headers()
        self.wfile.write(Fake.reply)

    def log_message(self, *a):
        pass


def answer(content, finish="stop"):
    return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}],
                       "usage": {"prompt_tokens": 700, "completion_tokens": 40}}).encode()


class DeepSeekTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.r = DeepSeek(KEY, url=f"http://127.0.0.1:{self.srv.server_port}/", timeout=2)

    def ask(self, status, reply):
        Fake.status, Fake.reply = status, reply
        return self.r.identify(b"\xff\xd8jpeg", 22.3)

    def test_good_answer(self):
        c = self.ask(200, answer('{"known":true,"currency":"USD","amount":"0.25","in_use":true,"confidence":0.9}'))
        self.assertEqual(c.key, "USD:0.25")
        head, body = Fake.seen
        self.assertEqual(head["Authorization"], f"Bearer {KEY}")
        self.assertEqual((body["model"], body["response_format"], body["thinking"]),
                         ("deepseek-flash", {"type": "json_object"}, {"type": "disabled"}))
        self.assertIn("22.3 mm", body["messages"][1]["content"][0]["text"])
        self.assertTrue(body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(self.r.tokens, {"in": 700, "out": 40})
        self.assertAlmostEqual(self.r.last.cents, 0.0258)       # US cents, at the dear hours

    def test_an_openrouter_key_uses_openrouter(self):
        self.r = DeepSeek("sk-or-v1-secret", url=self.r.url, timeout=2)
        c = self.ask(200, answer('{"known":true,"currency":"EUR","amount":"2","in_use":true,"confidence":0.9}'))
        self.assertEqual(c.key, "EUR:2")
        body = Fake.seen[1]
        self.assertEqual((body["model"], body["reasoning"]), (recognise.ROUTER_MODEL, {"enabled": False}))
        self.assertEqual(body["provider"], {"only": ["deepseek"]})     # so the owner's DeepSeek account pays
        self.assertNotIn("thinking", body)
        self.assertAlmostEqual(self.r.last.cents, 0.0258)

    def test_the_key_decides_where_the_photo_goes(self):
        for key, url in (("sk-abc", recognise.URL), ("sk-or-v1-abc", recognise.ROUTER_URL)):
            with mock.patch("urllib.request.urlopen", side_effect=OSError) as send:
                with self.assertRaises(Offline):
                    DeepSeek(key).identify(b"x")
            self.assertEqual(send.call_args[0][0].full_url, url)

    def test_unsure_blank_or_cut_off_is_none(self):
        good = '{"known":true,"currency":"USD","amount":"0.25","in_use":true,"confidence":0.9}'
        self.assertIsNone(self.ask(200, answer("     ")))
        self.assertIsNone(self.ask(200, answer('{"known": false}')))
        self.assertIsNone(self.ask(200, answer(good, finish="length")))
        self.assertIsNone(self.ask(200, answer(good, finish="content_filter")))

    def test_an_unsure_answer_is_passed_on_to_be_judged(self):
        c = self.ask(200, answer('{"known":true,"currency":"USD","amount":"0.25","in_use":true,"confidence":0.3}'))
        self.assertEqual((c.key, c.confidence), ("USD:0.25", 0.3))

    def test_it_is_told_to_describe_first(self):
        text = '{"metal":"bimetal, yellow centre","read":"5","known":false}'
        no = self.ask(200, answer(text))
        self.assertEqual((bool(no), no.metal, no.read), (False, "bimetal, yellow centre", "5"))
        said, body = Fake.seen[1]["messages"][0]["content"], Fake.seen[1]
        self.assertTrue(said.index('"metal"') < said.index('"read"') < said.index('"known"'))
        self.assertIn("readable", said)
        self.assertEqual(body["max_tokens"], 400)

    def test_errors_a_person_must_fix(self):
        for code in (400, 401, 402, 422):
            with self.assertRaises(Refused) as e:
                self.ask(code, KEY.encode())
            self.assertNotIn(KEY, str(e.exception))

    def test_errors_worth_retrying(self):
        for code in (429, 500, 503):
            with self.assertRaises(Offline) as e:
                self.ask(code, KEY.encode())
            self.assertNotIn(KEY, str(e.exception))
        for junk in (b"<html>", b"[]", b'{"choices":[]}'):
            with self.assertRaises(Offline):
                self.ask(200, junk)

    def sent(self, edges=lambda: True, jpeg=None):
        """The request body for one photo -> (system prompt, the pictures in order, decoded from base64)."""
        self.r.edges = edges
        Fake.status, Fake.reply = 200, answer('{"known": false}')
        self.r.identify(jpeg or photo(), 22.3)
        body = Fake.seen[1]
        parts = body["messages"][1]["content"]
        self.assertEqual(parts[0]["type"], "text")
        return body["messages"][0]["content"], [base64.b64decode(p["image_url"]["url"].split(",", 1)[1]) for p in parts[1:]]

    def test_the_plain_photo_first_then_the_red_one(self):
        said, pictures = self.sent()
        self.assertEqual(pictures, [photo(), edges_jpeg(photo())])
        self.assertEqual(said, recognise.PROMPT + "\n" + recognise.RED_NOTE)
        self.assertIn("not a colour of the coin", recognise.RED_NOTE)
        self.assertAlmostEqual(self.r.last.cents, 0.0258)

    def test_the_red_picture_can_be_turned_off(self):
        said, pictures = self.sent(lambda: False)
        self.assertEqual((said, pictures), (recognise.PROMPT, [photo()]))
        self.assertIs(DEFAULTS["red_edges"], True)

    def test_a_photo_that_cannot_be_drawn_on_goes_alone(self):
        said, pictures = self.sent(jpeg=b"\xff\xd8jpeg")
        self.assertEqual((said, pictures), (recognise.PROMPT, [b"\xff\xd8jpeg"]))

    def test_no_connection(self):
        with self.assertRaises(Offline):
            DeepSeek(KEY, url="http://127.0.0.1:1/", timeout=1).identify(b"x")


if __name__ == "__main__":
    unittest.main()
