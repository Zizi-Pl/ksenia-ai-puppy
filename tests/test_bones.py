"""Bones: the daily limit, the wardrobe, rewards from the parent and their routes (no network, no keys)."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import isolation  # noqa: F401  (chooses the temporary data folder)

from constants import Shop, StateKey
from ksenia import app, bones, claude, conversation, handler, limits, settings_form
from ksenia.claude import ChatResult

handler.Handler.log_message = lambda *a: None


def open_all_day(ctx):
    ctx.settings.values.update({"godzina_od": "00:00", "godzina_do": "00:00", "zabawa_max_min": 0})


def give(ctx, n):
    for _ in range(n):
        bones.award(ctx, True)


class TestEarning(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_daily_limit_stops_awards_but_keeps_total(self):
        self.ctx.settings.values["kosteczki_dziennie"] = 2
        self.assertTrue(bones.award(self.ctx, True).awarded)
        self.assertTrue(bones.award(self.ctx, True).awarded)
        self.assertTrue(bones.can_award_today(self.ctx) is False)
        third = bones.award(self.ctx, True)
        self.assertFalse(third.awarded)
        self.assertEqual((third.total, third.today), (2, 2))

    def test_new_day_starts_from_zero(self):
        self.ctx.settings.values["kosteczki_dziennie"] = 1
        self.ctx.database.set_state(StateKey.BONES_TODAY, {"dzien": "2000-01-01", "ile": 9})
        self.assertTrue(bones.award(self.ctx, True).awarded)

    def test_daily_limit_setting_is_capped(self):
        merged = settings_form.merge_settings(
            self.ctx.settings.values, {"kosteczki_dziennie": "5000"}
        )
        self.assertEqual(merged["kosteczki_dziennie"], settings_form.MAX_DAILY_BONES)

    def test_zero_means_no_limit(self):
        self.ctx.settings.values["kosteczki_dziennie"] = 0
        give(self.ctx, 30)
        self.assertEqual(bones.balance(self.ctx).today, 30)

    def test_prompt_says_no_more_bones_when_limit_reached(self):
        open_all_day(self.ctx)
        self.ctx.settings.values.update({"anthropic_klucz": "sk-test", "kosteczki_dziennie": 1})
        systems = []

        def fake(system, messages, model, key):
            systems.append(system)
            return ChatResult(claude.ksenia_reply("Brawo!", "duma", True, True), 1, 1)

        with mock.patch.object(claude, "ask_claude", fake):
            first = conversation.chat(self.ctx, "56", "tabliczka")
            second = conversation.chat(self.ctx, "42", "tabliczka")
        self.assertNotIn("DZISIAJ BEZ KOSTECZEK", systems[0])
        self.assertIn("DZISIAJ BEZ KOSTECZEK", systems[1])
        self.assertTrue(first["kosteczka"])
        self.assertFalse(second["kosteczka"])  # Claude said yes, but the limit is used up
        self.assertEqual((second["kosteczki"], second["bones_balance"]), (1, 1))


class TestWords(unittest.TestCase):
    def test_bones_word(self):
        words = {n: bones.bones_word(n) for n in (1, 2, 4, 5, 12, 14, 22, 25)}
        self.assertEqual(
            words,
            {
                1: "kosteczka",
                2: "kosteczki",
                4: "kosteczki",
                5: "kosteczek",
                12: "kosteczek",
                14: "kosteczek",
                22: "kosteczki",
                25: "kosteczek",
            },
        )


class TestSpending(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        open_all_day(self.ctx)

    def test_buy_needs_enough_bones(self):
        give(self.ctx, 4)
        with self.assertRaisesRegex(bones.ShopError, "Brakuje jeszcze 1 kosteczka"):
            bones.buy(self.ctx, "obroza_niebieska")
        give(self.ctx, 1)
        shop = bones.buy(self.ctx, "obroza_niebieska")
        self.assertEqual(shop["bones_balance"], 0)
        self.assertEqual(shop["kosteczki"], 5)  # the total earned does not drop
        item = next(i for i in shop["wardrobe"] if i["id"] == "obroza_niebieska")
        self.assertTrue(item["owned"] and item["worn"])

    def test_cannot_buy_twice_or_unknown(self):
        give(self.ctx, 20)
        bones.buy(self.ctx, "bandana")
        with self.assertRaisesRegex(bones.ShopError, "już ma"):
            bones.buy(self.ctx, "bandana")
        with self.assertRaises(bones.ShopError):
            bones.buy(self.ctx, "rakieta")

    def test_one_item_per_slot_and_taking_off(self):
        give(self.ctx, 10)
        bones.buy(self.ctx, "obroza_niebieska")
        bones.buy(self.ctx, "obroza_zielona")
        self.assertEqual(bones.worn(self.ctx), ["obroza_zielona"])
        bones.wear(self.ctx, "obroza_niebieska", True)
        self.assertEqual(bones.worn(self.ctx), ["obroza_niebieska"])
        bones.wear(self.ctx, "obroza_niebieska", False)
        self.assertEqual(bones.worn(self.ctx), [])
        with self.assertRaisesRegex(bones.ShopError, "najpierw kupić"):
            bones.wear(self.ctx, "czapka", True)

    def test_shop_is_closed_during_a_break(self):
        give(self.ctx, 10)
        closed = limits.Availability(False, "przerwa", "Idę na spacer.", "12:00")
        with mock.patch.object(limits, "check_availability", return_value=closed):
            with self.assertRaisesRegex(bones.ShopError, "spacer") as e:
                bones.buy(self.ctx, "bandana")
        self.assertEqual(e.exception.status, 403)

    def test_reward_order_hand_over_and_cancel(self):
        give(self.ctx, 12)
        reward = bones.add_reward(self.ctx, "  Spacer   z Ksenią ", 10)
        shop = bones.order(self.ctx, reward)
        self.assertEqual(shop["bones_balance"], 2)
        self.assertEqual(
            shop["rewards"],
            [{"id": reward, "name": "Spacer z Ksenią", "price": 10, "pending": True}],
        )
        with self.assertRaisesRegex(bones.ShopError, "czeka"):
            bones.order(self.ctx, reward)
        order = bones.parent_report(self.ctx)["purchases"][0]
        self.assertEqual(order["status"], Shop.PENDING)
        bones.settle_order(self.ctx, order["id"], handed_over=False)
        self.assertEqual(bones.balance(self.ctx).balance, 12)  # bones back
        with self.assertRaisesRegex(bones.ShopError, "załatwione"):
            bones.settle_order(self.ctx, order["id"], handed_over=True)
        bones.order(self.ctx, reward)
        order = bones.parent_report(self.ctx)["purchases"][0]
        bones.settle_order(self.ctx, order["id"], handed_over=True)
        self.assertEqual(bones.balance(self.ctx).balance, 2)

    def test_trick_costs_one_bone_each_time(self):
        give(self.ctx, 2)
        self.assertEqual(bones.trick(self.ctx, "obrocik")["bones_balance"], 1)
        shop = bones.trick(self.ctx, "obrocik")
        self.assertEqual((shop["bones_balance"], shop["trick"]), (0, "obrocik"))
        with self.assertRaisesRegex(bones.ShopError, "Brakuje jeszcze 1 kosteczka"):
            bones.trick(self.ctx, "taniec")
        with self.assertRaises(bones.ShopError):
            bones.trick(self.ctx, "salto")
        tricks = [p for p in bones.parent_report(self.ctx)["purchases"] if p["kind"] == Shop.TRICK]
        self.assertEqual([p["status"] for p in tricks], [Shop.PERFORMED] * 2)

    def test_old_pending_orders_stay_on_the_parents_list(self):
        self.ctx.settings.values["kosteczki_dziennie"] = 0
        give(self.ctx, 100)
        reward = bones.add_reward(self.ctx, "Bajka", 1)
        bones.order(self.ctx, reward)
        for _ in range(bones.PARENT_ORDER_HISTORY + 5):
            bones.trick(self.ctx, "lapa")
        report = bones.parent_report(self.ctx)
        self.assertNotIn(Shop.PENDING, [p["status"] for p in report["purchases"]])
        self.assertEqual([p["name"] for p in report["pending"]], ["Bajka"])

    def test_parent_sets_prices(self):
        give(self.ctx, 10)
        bones.set_price(self.ctx, "czapka", 3)
        bones.set_price(self.ctx, "taniec", 2)
        shop = bones.shop(self.ctx)
        self.assertEqual(next(i["price"] for i in shop["wardrobe"] if i["id"] == "czapka"), 3)
        self.assertEqual(next(t["price"] for t in shop["tricks"] if t["id"] == "taniec"), 2)
        self.assertEqual(bones.buy(self.ctx, "czapka")["bones_balance"], 7)
        self.assertEqual(bones.trick(self.ctx, "taniec")["bones_balance"], 5)
        bones.set_price(self.ctx, "czapka", 15)  # the default again
        self.assertEqual(self.ctx.database.get_state(StateKey.PRICES), {"taniec": 2})
        listed = {p["id"]: p for p in bones.parent_report(self.ctx)["price_list"]}
        self.assertEqual((listed["czapka"]["price"], listed["taniec"]["default_price"]), (15, 1))
        for thing, price in (("rakieta", 5), ("czapka", 0), ("czapka", "dużo")):
            with self.assertRaises(bones.ShopError):
                bones.set_price(self.ctx, thing, price)

    def test_parent_undoes_any_purchase(self):
        give(self.ctx, 15)
        reward = bones.add_reward(self.ctx, "Bajka", 3)
        bones.buy(self.ctx, "bandana")
        bones.trick(self.ctx, "obrocik")
        bones.order(self.ctx, reward)
        self.assertEqual(bones.balance(self.ctx).balance, 1)
        for p in bones.parent_report(self.ctx)["purchases"]:
            bones.undo_purchase(self.ctx, p["id"])
        report = bones.parent_report(self.ctx)
        self.assertEqual(report["bones_balance"], 15)
        self.assertEqual(report["pending"], [])
        self.assertEqual(bones.worn(self.ctx), [])
        item = next(i for i in bones.shop(self.ctx)["wardrobe"] if i["id"] == "bandana")
        self.assertFalse(item["owned"])
        bones.buy(self.ctx, "bandana")  # can be bought again
        with self.assertRaisesRegex(bones.ShopError, "już cofnięty"):
            bones.undo_purchase(self.ctx, report["purchases"][0]["id"])
        with self.assertRaises(bones.ShopError):
            bones.undo_purchase(self.ctx, 9999)

    def test_reward_validation_and_removal(self):
        for name, price in (("", 5), ("x" * 61, 5), ("Bajka", 0), ("Bajka", "dużo")):
            with self.assertRaises(bones.ShopError):
                bones.add_reward(self.ctx, name, price)
        reward = bones.add_reward(self.ctx, "Bajka", "7")
        bones.remove_reward(self.ctx, reward)
        self.assertEqual(bones.shop(self.ctx)["rewards"], [])
        with self.assertRaises(bones.ShopError):
            bones.order(self.ctx, reward)

    def test_concurrent_purchases_cannot_overspend(self):
        give(self.ctx, 10)
        errors = []

        def buy(item):
            try:
                bones.buy(self.ctx, item)
            except bones.ShopError as e:
                errors.append(e)

        threads = [
            threading.Thread(target=buy, args=(i,)) for i in ("bandana", "czapka", "okulary")
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(errors), 2)
        self.assertEqual(bones.balance(self.ctx).balance, 0)


class TestRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = isolation.new_context()
        open_all_day(cls.ctx)
        cls.srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, cls.ctx)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            self.url + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_tablet_shop_flow(self):
        give(self.ctx, 10)
        status, shop = self.call("/api/shop")
        self.assertEqual(status, 200)
        self.assertEqual(len(shop["wardrobe"]), len(bones.WARDROBE))
        status, shop = self.call("/api/shop/buy", {"item": "bandana"})
        self.assertEqual((status, shop["bones_balance"]), (200, 0))
        status, err = self.call("/api/shop/buy", {"item": "czapka"})
        self.assertEqual(status, 400)
        self.assertIn("Brakuje", err["error"])
        status, tablet = self.call("/api/status")
        self.assertEqual(tablet["wardrobe_worn"], ["bandana"])
        self.assertEqual(tablet["bones_balance"], 0)

    def test_parent_routes_need_the_token(self):
        self.assertEqual(self.call("/api/bones")[0], 403)
        self.assertEqual(self.call("/api/rewards/add", {"name": "x", "price": 1})[0], 403)


if __name__ == "__main__":
    unittest.main()
