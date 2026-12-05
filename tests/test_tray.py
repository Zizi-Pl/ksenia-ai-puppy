"""Tests of the functions used by the tray icon: parent pause, QR page, icons, status."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

import tray  # noqa: E402
from constants import Reason  # noqa: E402
from ksenia import app, claude, conversation, handler, limits, network, pages, settings  # noqa: E402
from ksenia.claude import ChatResult  # noqa: E402


class TestTray(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        self.ctx.settings.values.clear()
        self.ctx.settings.values.update(dict(settings.DEFAULTS))
        self.ctx.settings.values.update({"godzina_od": "00:00", "godzina_do": "00:00"})
        limits.resume(self.ctx)

    def test_pause_for_minutes_and_resume(self):
        now = time.time()
        until = limits.pause(self.ctx, 30, now)
        self.assertAlmostEqual(until, now + 1800, delta=1)
        s = limits.check_availability(self.ctx, now + 60)
        self.assertFalse(s["available"])
        self.assertEqual(s["reason"], "pauza")
        self.assertIn("Wrócę o", s["message"])
        self.assertTrue(limits.check_availability(self.ctx, now + 1801)["available"])
        limits.pause(self.ctx, 30, now)
        limits.resume(self.ctx)
        self.assertTrue(limits.check_availability(self.ctx, now + 60)["available"])

    def test_pause_until_tomorrow(self):
        self.ctx.settings.values["godzina_od"] = "07:00"
        self.ctx.settings.values["godzina_do"] = "23:59"
        now = time.mktime(time.strptime("2026-12-04 18:00", "%Y-%m-%d %H:%M"))
        until = limits.pause(self.ctx, None, now)
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.localtime(until)), "2026-12-05 07:00")
        s = limits.check_availability(self.ctx, now + 60)
        self.assertIn("jutro o 07:00", s["message"])

    def test_chat_during_pause_skips_claude(self):
        calls = []
        original = claude.ask_claude
        claude.ask_claude = lambda *a: (
            calls.append(a)
            or ChatResult(
                {"tekst": "x", "emocja": "spokoj", "kosteczka": False, "czeka_na_odpowiedz": False},
                1,
                1,
            )
        )
        self.ctx.settings.values["anthropic_klucz"] = "sk-test"
        try:
            limits.pause(self.ctx, 15)
            d = conversation.chat(self.ctx, "Hej")
            self.assertFalse(d["ok"])
            self.assertEqual(calls, [])
        finally:
            claude.ask_claude = original

    def test_extra_minutes(self):
        self.ctx.settings.values.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        for minute in range(0, 30, 5):
            limits.check_availability(self.ctx, t + minute * 60, activity=True)
        self.assertFalse(
            limits.check_availability(self.ctx, t + 30 * 60, activity=True)["available"]
        )  # break
        s = limits.add_minutes(self.ctx, 15, t + 31 * 60)  # the parent grants 15 min
        self.assertTrue(s["available"])
        self.assertEqual(s["play_left_min"], 15)
        self.assertTrue(
            limits.check_availability(self.ctx, t + 40 * 60, activity=True)["available"]
        )
        self.assertFalse(
            limits.check_availability(self.ctx, t + 47 * 60, activity=True)["available"]
        )  # the 15 min have passed
        # during play: adding moves the end
        limits.resume(self.ctx)
        limits.check_availability(self.ctx, t + 100 * 60, activity=True)
        s = limits.add_minutes(self.ctx, 10, t + 110 * 60)
        self.assertEqual(s["play_left_min"], 30)  # 20 left + 10
        # adding minutes also ends the parent's pause
        limits.pause(self.ctx, 60, t + 111 * 60)
        self.assertTrue(limits.add_minutes(self.ctx, 5, t + 112 * 60)["available"])

    def test_qr_page(self):
        html = pages.connect_html(self.ctx)
        self.assertIn("<svg", html)
        self.assertIn(network.lan_address(), html)

    def test_icons(self):
        for paused in (False, True):
            im = tray.draw_icon(paused, 64)
            self.assertEqual(im.size, (64, 64))
            self.assertEqual(im.getpixel((32, 4))[2] > 150, True)  # blue ring at the top
        self.assertNotEqual(tray.draw_icon(False).tobytes(), tray.draw_icon(True).tobytes())

    def test_menu_texts(self):
        self.assertIn("Ksenia dostępna", tray.status_text(self.ctx))
        limits.pause(self.ctx, 15)
        self.assertIn("Przerwa do", tray.status_text(self.ctx))
        self.assertIn("Wiadomości dziś", tray.messages_text(self.ctx))
        self.ctx.tablet.seen("192.168.1.50")
        self.assertEqual(tray.tablet_text(self.ctx), "📱 Tablet: połączony")

    def test_status_and_tooltip_for_every_reason(self):
        reasons = [v for k, v in vars(Reason).items() if not k.startswith("_")]
        self.assertEqual(set(reasons), set(tray.UNAVAILABLE_TEXTS))
        original = limits.check_availability
        try:
            for reason in reasons:
                limits.check_availability = lambda ctx, reason=reason: {
                    "available": False,
                    "reason": reason,
                    "back_at": "07:00",
                }
                self.assertTrue(tray.status_text(self.ctx))
                self.assertIn(tray.status_text(self.ctx).split(" ", 1)[1], tray.tooltip(self.ctx))
        finally:
            limits.check_availability = original

    def test_status_when_daily_limit_used_up(self):
        self.ctx.settings.values["limit_dzienny"] = 1
        original = limits.messages_today
        limits.messages_today = lambda ctx, now=None: 1
        try:
            self.assertEqual(limits.check_availability(self.ctx)["reason"], Reason.LIMIT)
            self.assertEqual(tray.status_text(self.ctx), "🔒 Limit na dziś wyczerpany")
            self.assertIn("Limit na dziś wyczerpany", tray.tooltip(self.ctx))
        finally:
            limits.messages_today = original

    def test_tooltip(self):
        self.ctx.tablet.seen("192.168.1.50")
        d = tray.tooltip(self.ctx)
        self.assertLessEqual(len(d), 127)
        self.assertIn("Tablet: połączony (192.168.1.50)", d)
        self.assertIn(network.lan_address(), d)
        self.ctx.connection.set_cert({}, 8443)
        self.assertIn(":8443 (https)", tray.tooltip(self.ctx))

    def test_qr_page_as_html(self):
        import http.client
        import threading

        srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, self.ctx)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", "/polacz")
            r = c.getresponse()
            self.assertEqual(r.getheader("Content-Type"), "text/html; charset=utf-8")
            self.assertIn("https) nie działa".encode(), r.read())  # without https – warning
            c.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_autostart_command(self):
        self.assertIn("start.py", tray._startup_command())


if __name__ == "__main__":
    unittest.main()
