"""Bones: earning them (with a daily limit) and spending them in Ksenia's wardrobe and on rewards
the parent sets.

Every bone ever earned stays counted in StateKey.BONES. The balance the child can spend is that
total minus the price of every purchase that was not cancelled, so a cancelled reward order gives
the bones back without a separate counter.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from constants import Format, Shop, StateKey
from ksenia import limits
from utils import format_time

if TYPE_CHECKING:
    from ksenia.context import AppContext

MAX_REWARDS = 20
MAX_REWARD_NAME = 60
MAX_PRICE = 1000
PARENT_ORDER_HISTORY = 50


class ShopError(Exception):
    """A purchase, order or change that is not allowed; the message is shown in Polish."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class WardrobeItem:
    id: str  # stored in the zakupy table and in StateKey.WORN; read by www/ksenia.js
    name: str
    emoji: str
    slot: str  # one item per slot can be worn at a time
    price: int


# The drawings are in www/ksenia.html (groups with id "acc-<id>"; collars change the collar colour).
WARDROBE = (
    WardrobeItem("obroza_niebieska", "Niebieska obroża", "💙", "obroza", 5),
    WardrobeItem("obroza_zielona", "Zielona obroża", "💚", "obroza", 5),
    WardrobeItem("bandana", "Bandana w kropki", "🧣", "szyja", 10),
    WardrobeItem("czapka", "Czapka z daszkiem", "🧢", "glowa", 15),
    WardrobeItem("okulary", "Okulary przeciwsłoneczne", "🕶️", "oczy", 15),
    WardrobeItem("pajaczek", "Zawieszka z pajączkiem", "🕷️", "zawieszka", 20),
)
WARDROBE_BY_ID = {item.id: item for item in WARDROBE}


@dataclass(frozen=True)
class Trick:
    id: str  # stored in the zakupy table; www/ksenia.js has the animation and the words for each
    name: str
    emoji: str
    price: int  # paid for every show, like a treat for a real dog


TRICKS = (
    Trick("obrocik", "Obrocik", "🌀", 1),
    Trick("prosi", "Ładnie proś", "🙏", 1),
    Trick("lapa", "Podaj łapę", "🐾", 1),
    Trick("taniec", "Taniec hip-hop", "🎤", 1),
)
TRICKS_BY_ID = {trick.id: trick for trick in TRICKS}


def _prices(tx) -> dict:
    """The parent's prices; an item missing here costs its default price."""
    return tx.get_state(StateKey.PRICES) or {}


def _price_of(prices: dict, thing) -> int:
    return int(prices.get(thing.id, thing.price))


@dataclass
class Award:
    """The result of one reply: whether a bone was given and the counters after it."""

    awarded: bool
    total: int
    today: int


@dataclass
class Balance:
    total: int  # all bones ever earned
    today: int  # earned today
    daily_limit: int  # 0 = no limit
    balance: int  # left to spend

    def to_dict(self):
        return {
            "kosteczki": self.total,
            "bones_today": self.today,
            "bones_daily_limit": self.daily_limit,
            "bones_balance": self.balance,
        }


def _day(now=None):
    return format_time(Format.DATE, now)


def _today_count(tx, day):
    value = tx.get_state(StateKey.BONES_TODAY) or {}
    return int(value.get("ile", 0)) if value.get("dzien") == day else 0


def daily_limit(ctx: AppContext) -> int:
    return ctx.settings.int_setting("kosteczki_dziennie")


def can_award_today(ctx: AppContext, now=None) -> bool:
    """False when today's bone limit is used up (then Ksenia is told not to give bones)."""
    limit = daily_limit(ctx)
    if not limit:
        return True
    with ctx.database.transaction() as tx:
        return _today_count(tx, _day(now)) < limit


def award(ctx: AppContext, bone, now=None) -> Award:
    """Counts a bone Ksenia gave, unless today's limit is used up. Atomic."""
    day = _day(now)
    limit = daily_limit(ctx)
    with ctx.database.write_transaction() as tx:
        total = int(tx.get_state(StateKey.BONES, 0))
        today = _today_count(tx, day)
        if not bone or (limit and today >= limit):
            return Award(False, total, today)
        total += 1
        today += 1
        tx.set_state(StateKey.BONES, total)
        tx.set_state(StateKey.BONES_TODAY, {"dzien": day, "ile": today})
        return Award(True, total, today)


def _balance(tx) -> int:
    return int(tx.get_state(StateKey.BONES, 0)) - tx.bones_spent(Shop.CANCELLED)


def _balance_in(ctx: AppContext, tx, now=None) -> Balance:
    return Balance(
        total=int(tx.get_state(StateKey.BONES, 0)),
        today=_today_count(tx, _day(now)),
        daily_limit=daily_limit(ctx),
        balance=_balance(tx),
    )


def balance(ctx: AppContext, now=None) -> Balance:
    with ctx.database.transaction() as tx:
        return _balance_in(ctx, tx, now)


def bones_word(n: int) -> str:
    """The Polish form after a number: 1 kosteczka, 2–4 kosteczki (not 12–14), otherwise kosteczek."""
    if n == 1:
        return "kosteczka"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "kosteczki"
    return "kosteczek"


def _check_open(ctx: AppContext):
    """The wardrobe and the rewards are part of playing: closed during breaks and outside hours."""
    availability = limits.check_availability(ctx)
    if not availability.available:
        raise ShopError(availability.message or "Teraz Ksenia odpoczywa.", 403)


def _pay(tx, price, kind, item, name, status) -> int:
    left = _balance(tx)
    if left < price:
        missing = price - left
        raise ShopError("Brakuje jeszcze %d %s." % (missing, bones_word(missing)))
    return tx.add_purchase(kind, item, name, price, status)


# --- the child's tablet ---------------------------------------------------------
def shop(ctx: AppContext, now=None):
    """Everything the shop screen on the tablet shows."""
    with ctx.database.transaction() as tx:
        owned = {p.item for p in tx.purchases(Shop.WARDROBE) if p.status == Shop.BOUGHT}
        pending = {p.item for p in tx.purchases(Shop.REWARD) if p.status == Shop.PENDING}
        worn = worn_items(tx)
        rewards = tx.rewards()
        counters = _balance_in(ctx, tx, now)  # the same snapshot as the item states
        prices = _prices(tx)
    return {
        **counters.to_dict(),
        "wardrobe": [
            {
                **asdict(item),
                "price": _price_of(prices, item),
                "owned": item.id in owned,
                "worn": item.id in worn,
            }
            for item in WARDROBE
        ],
        "rewards": [
            {"id": r.id, "name": r.name, "price": r.price, "pending": str(r.id) in pending}
            for r in rewards
        ],
        "tricks": [{**asdict(t), "price": _price_of(prices, t)} for t in TRICKS],
    }


def worn_items(tx) -> list[str]:
    worn = tx.get_state(StateKey.WORN) or []
    return [i for i in worn if i in WARDROBE_BY_ID]


def worn(ctx: AppContext) -> list[str]:
    with ctx.database.transaction() as tx:
        return worn_items(tx)


def buy(ctx: AppContext, item_id) -> dict:
    """Buys a wardrobe item and puts it on Ksenia."""
    item = WARDROBE_BY_ID.get(str(item_id or ""))
    if not item:
        raise ShopError("Nie ma takiej rzeczy w szafie.")
    _check_open(ctx)
    with ctx.database.write_transaction() as tx:
        if any(p.item == item.id and p.status == Shop.BOUGHT for p in tx.purchases(Shop.WARDROBE)):
            raise ShopError("Ksenia już ma tę rzecz.")
        _pay(tx, _price_of(_prices(tx), item), Shop.WARDROBE, item.id, item.name, Shop.BOUGHT)
        _wear(tx, item, True)
    return shop(ctx)


def _wear(tx, item: WardrobeItem, on: bool):
    worn = [i for i in worn_items(tx) if WARDROBE_BY_ID[i].slot != item.slot]
    if on:
        worn.append(item.id)
    tx.set_state(StateKey.WORN, worn)


def wear(ctx: AppContext, item_id, on) -> dict:
    """Puts an owned item on Ksenia (taking off another one from the same place) or takes it off."""
    item = WARDROBE_BY_ID.get(str(item_id or ""))
    if not item:
        raise ShopError("Nie ma takiej rzeczy w szafie.")
    _check_open(ctx)
    with ctx.database.write_transaction() as tx:
        if not any(
            p.item == item.id and p.status == Shop.BOUGHT for p in tx.purchases(Shop.WARDROBE)
        ):
            raise ShopError("Tej rzeczy trzeba najpierw kupić.")
        _wear(tx, item, bool(on))
    return shop(ctx)


def _int_id(value, missing_message):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ShopError(missing_message, 404)


def trick(ctx: AppContext, trick_id) -> dict:
    """Pays for one show of a trick. The tablet plays it after the server says yes."""
    chosen = TRICKS_BY_ID.get(str(trick_id or ""))
    if not chosen:
        raise ShopError("Ksenia nie zna takiej sztuczki.", 404)
    _check_open(ctx)
    with ctx.database.write_transaction() as tx:
        _pay(tx, _price_of(_prices(tx), chosen), Shop.TRICK, chosen.id, chosen.name, Shop.PERFORMED)
    return {**shop(ctx), "trick": chosen.id}


def order(ctx: AppContext, reward_id) -> dict:
    """Orders a reward: pays for it now; the parent hands it over (or cancels and gives bones back)."""
    reward_id = _int_id(reward_id, "Nie ma takiej nagrody.")
    _check_open(ctx)
    with ctx.database.write_transaction() as tx:
        reward = tx.reward(reward_id)
        if not reward:
            raise ShopError("Nie ma takiej nagrody.", 404)
        if any(
            p.item == str(reward.id) and p.status == Shop.PENDING for p in tx.purchases(Shop.REWARD)
        ):
            raise ShopError("Ta nagroda już czeka na rodzica.")
        _pay(tx, reward.price, Shop.REWARD, str(reward.id), reward.name, Shop.PENDING)
    return shop(ctx)


# --- the parent --------------------------------------------------------------------
def parent_report(ctx: AppContext, now=None):
    with ctx.database.transaction() as tx:
        rewards = tx.rewards()
        # all waiting orders, however old, so the parent can always settle them
        pending = tx.purchases(Shop.REWARD, Shop.PENDING)
        orders = tx.purchases(limit=PARENT_ORDER_HISTORY)
        counters = _balance_in(ctx, tx, now)
        prices = _prices(tx)
    return {
        **counters.to_dict(),
        "price_list": [
            {
                "id": thing.id,
                "name": thing.name,
                "emoji": thing.emoji,
                "kind": kind,
                "price": _price_of(prices, thing),
                "default_price": thing.price,
            }
            for kind, things in ((Shop.WARDROBE, WARDROBE), (Shop.TRICK, TRICKS))
            for thing in things
        ],
        "rewards": [asdict(r) for r in rewards],
        "pending": [asdict(p) for p in pending],
        "purchases": [asdict(p) for p in orders],
    }


def _price(value):
    try:
        price = int(value)
    except (TypeError, ValueError):
        raise ShopError("Cena musi być liczbą kosteczek.")
    if not 1 <= price <= MAX_PRICE:
        raise ShopError("Cena musi być od 1 do %d kosteczek." % MAX_PRICE)
    return price


def add_reward(ctx: AppContext, name, price) -> int:
    name = " ".join(str(name or "").split())
    if not name:
        raise ShopError("Wpisz, co to za nagroda.")
    if len(name) > MAX_REWARD_NAME:
        raise ShopError("Nazwa nagrody może mieć najwyżej %d znaków." % MAX_REWARD_NAME)
    price = _price(price)
    with ctx.database.write_transaction() as tx:
        if len(tx.rewards()) >= MAX_REWARDS:
            raise ShopError("Można mieć najwyżej %d nagród." % MAX_REWARDS)
        return tx.add_reward(name, price)


def remove_reward(ctx: AppContext, reward_id) -> None:
    """Removes a reward from the list. Orders already placed stay and can still be settled."""
    reward_id = _int_id(reward_id, "Nie ma takiej nagrody.")
    with ctx.database.transaction() as tx:
        if not tx.remove_reward(reward_id):
            raise ShopError("Nie ma takiej nagrody.", 404)


def settle_order(ctx: AppContext, purchase_id, handed_over: bool) -> None:
    """The parent marks an ordered reward as given, or cancels it (the bones go back)."""
    purchase_id = _int_id(purchase_id, "Nie ma takiego zamówienia.")
    with ctx.database.write_transaction() as tx:
        p = tx.purchase(purchase_id)
        if not p or p.kind != Shop.REWARD:
            raise ShopError("Nie ma takiego zamówienia.", 404)
        if p.status != Shop.PENDING:
            raise ShopError("To zamówienie jest już załatwione.")
        tx.set_purchase_status(p.id, Shop.HANDED_OVER if handed_over else Shop.CANCELLED)


def set_price(ctx: AppContext, thing_id, price) -> None:
    """The parent changes the price of a wardrobe item or a trick. Purchases already made keep the
    price they were paid (an undo gives exactly that back)."""
    thing = WARDROBE_BY_ID.get(str(thing_id or "")) or TRICKS_BY_ID.get(str(thing_id or ""))
    if not thing:
        raise ShopError("Nie ma takiej rzeczy ani sztuczki.", 404)
    price = _price(price)
    with ctx.database.write_transaction() as tx:
        prices = _prices(tx)
        if price == thing.price:
            prices.pop(thing.id, None)  # back to the default
        else:
            prices[thing.id] = price
        tx.set_state(StateKey.PRICES, prices)


def undo_purchase(ctx: AppContext, purchase_id) -> None:
    """The parent undoes any purchase (e.g. a test one): the bones go back, a wardrobe item is taken
    off Ksenia and can be bought again, a reward order disappears from the waiting list."""
    purchase_id = _int_id(purchase_id, "Nie ma takiego zakupu.")
    with ctx.database.write_transaction() as tx:
        p = tx.purchase(purchase_id)
        if not p:
            raise ShopError("Nie ma takiego zakupu.", 404)
        if p.status == Shop.CANCELLED:
            raise ShopError("Ten zakup jest już cofnięty.")
        tx.set_purchase_status(p.id, Shop.CANCELLED)
        if p.kind == Shop.WARDROBE:
            tx.set_state(StateKey.WORN, [i for i in worn_items(tx) if i != p.item])
