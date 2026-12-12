"""Business rules: pricing, the order state machine, and the money ledger.

Every mutation the API needs lives here so the views stay thin and the rules
stay testable in one place.
"""

from decimal import Decimal
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone

from .models import (
    ZERO,
    Delivery,
    DeliveryHandover,
    DeliveryOffer,
    DriverProfile,
    Order,
    OrderItem,
    Payment,
    PaymentWebhookEvent,
    Policy,
    PolicyAcceptance,
    Product,
    Rating,
    Report,
    Settlement,
    Store,
    SubOrder,
    Transaction,
    User,
    VerificationCheck,
    VerificationDocument,
    VerificationStatus,
    Wallet,
    money,
)

VOID = SubOrder.VOID_STATUSES


def money_str(value) -> str:
    """Money leaves the API as a string, so no float ever touches a piaster."""
    return f"{money(value):.2f}"


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------


def platform_fee() -> Decimal:
    return money(getattr(settings, "PLATFORM_FEE_EGP", Decimal("5.00")))


def delivery_fee() -> Decimal:
    return money(getattr(settings, "DELIVERY_FEE_EGP", Decimal("30.00")))


def max_stores() -> int:
    return int(getattr(settings, "MAX_STORES_PER_ORDER", 3))


def allowed_payment_methods():
    """Online methods only, unless cash is switched on for a pilot."""
    methods = [Payment.Method.CARD, Payment.Method.WALLET, Payment.Method.INSTAPAY]
    if getattr(settings, "ALLOW_CASH_ON_DELIVERY", False):
        methods.append(Payment.Method.CASH)
    return methods


def default_payment_method() -> str:
    return getattr(settings, "DEFAULT_PAYMENT_METHOD", Payment.Method.CARD)


def resolve_payment_method(method=None) -> str:
    """Pick a method and refuse one the platform does not accept."""
    method = method or default_payment_method()
    allowed = allowed_payment_methods()
    if method not in allowed:
        raise ValidationError(
            {
                "method": f"'{method}' is not accepted. Use one of: {', '.join(allowed)}."
            }
        )
    return method


def accept_timeout() -> timedelta:
    return timedelta(minutes=int(getattr(settings, "STORE_ACCEPT_TIMEOUT_MINUTES", 15)))


def compute_order_totals(lines):
    """Total up a cart.

    ``lines`` is any iterable of mappings with ``unit_price`` and ``quantity``.
    Returns goods_total, platform_fee, delivery_fee and total, all 2-place
    Decimals. The platform fee and the delivery fee are per order, not per
    store: that is why a 3-store cart does not cost 15 EGP in fees.
    """
    goods = ZERO
    for line in lines:
        goods += money(line["unit_price"]) * int(line["quantity"])
    goods = money(goods)
    fee = platform_fee()
    delivery = delivery_fee()
    return {
        "goods_total": goods,
        "platform_fee": fee,
        "delivery_fee": delivery,
        "total": money(goods + fee + delivery),
    }


# ---------------------------------------------------------------------------
# Wallets
# ---------------------------------------------------------------------------


def wallet_for(user: User) -> Wallet:
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


def platform_user() -> User:
    phone = getattr(settings, "PLATFORM_PHONE", "+201000000000")
    user = User.objects.filter(phone=phone).first()
    if user is None:
        user = User.objects.create_user(
            phone=phone,
            role=User.Role.ADMIN,
            full_name=getattr(settings, "PLATFORM_DISPLAY_NAME", "Platform"),
            is_staff=True,
        )
    return user


def platform_wallet() -> Wallet:
    return wallet_for(platform_user())


def order_split(order: Order) -> dict:
    """How the buyer's money is divided: stores, rider, platform.

    Reflects the live state, so a rejected slice drops out of the store share.
    """
    stores = []
    for sub in order.sub_orders.select_related("store").all():
        if sub.status in VOID:
            continue
        stores.append(
            {
                "sub_order_id": sub.id,
                "store_id": sub.store_id,
                "store_name": sub.store.name,
                "amount": money(sub.goods_total - sub.refunded_amount),
            }
        )
    store_total = money(sum((s["amount"] for s in stores), ZERO))
    still_running = bool(stores)
    rider_total = money(order.delivery_fee) if still_running else ZERO
    platform_total = money(order.platform_fee) if still_running else ZERO
    return {
        "stores": stores,
        "store_total": store_total,
        "rider_total": rider_total,
        "platform_total": platform_total,
        "total": money(store_total + rider_total + platform_total),
    }


# ---------------------------------------------------------------------------
# Creating an order
# ---------------------------------------------------------------------------


def create_order(buyer, city, lines, address=None, notes="", method=None):
    """Build an order from cart lines, one SubOrder per store.

    ``lines`` is a list of ``{"product": <Product>, "quantity": <int>}``.
    Raises ValidationError for anything the buyer could get wrong: too many
    stores, an unavailable product, a store in another city, quantity < 1.
    """
    if buyer.role not in (User.Role.BUYER, User.Role.ADMIN):
        raise ValidationError({"buyer": "Only buyers can place orders."})
    if not lines:
        raise ValidationError({"items": "An order needs at least one item."})
    if address is not None:
        if address.user_id != buyer.id:
            raise ValidationError({"address": "That address belongs to someone else."})
        if address.city_id != city.id:
            raise ValidationError({"address": "That address is in another city."})

    grouped = {}
    for line in lines:
        product = line["product"]
        quantity = int(line["quantity"])
        if quantity < 1:
            raise ValidationError({"items": f"Quantity for {product.name} must be at least 1."})
        if not isinstance(product, Product):
            raise ValidationError({"items": "Each line needs a product."})
        if not product.is_available:
            raise ValidationError({"items": f"{product.name} is not available right now."})
        if not product.store.is_active:
            raise ValidationError({"items": f"{product.store.name} is not active."})
        if not store_is_verified(product.store):
            raise ValidationError(
                {"items": f"{product.store.name} لسه تحت المراجعة، مش بيستقبل طلبات دلوقتي."}
            )
        if product.store.city_id != city.id:
            raise ValidationError(
                {"items": f"{product.name} is sold by a store in another city."}
            )
        grouped.setdefault(product.store, []).append((product, quantity))

    if len(grouped) > max_stores():
        raise ValidationError(
            {"items": f"A cart can hold items from at most {max_stores()} stores, "
                      f"this one has {len(grouped)}."}
        )

    method = resolve_payment_method(method)

    flat = [
        {"unit_price": product.price, "quantity": quantity}
        for items in grouped.values()
        for product, quantity in items
    ]
    totals = compute_order_totals(flat)

    with db_transaction.atomic():
        order = Order.objects.create(
            buyer=buyer,
            city=city,
            address=address,
            address_text=(address.line1 if address else ""),
            status=Order.Status.NEW,
            notes=notes,
            **totals,
        )
        deadline = timezone.now() + accept_timeout()
        for store, items in grouped.items():
            sub = SubOrder.objects.create(
                order=order,
                store=store,
                status=SubOrder.Status.NEW,
                goods_total=money(sum((p.price * q for p, q in items), ZERO)),
                accept_deadline=deadline,
            )
            for product, quantity in items:
                OrderItem.objects.create(
                    sub_order=sub,
                    product=product,
                    product_name=product.name,
                    unit_price=product.price,
                    quantity=quantity,
                )
        Payment.objects.create(
            order=order, method=method, status=Payment.Status.PENDING, amount=order.total
        )
    return order


# ---------------------------------------------------------------------------
# Payment
# ---------------------------------------------------------------------------


def mark_order_paid(order: Order, method=None, provider_reference=""):
    """Buyer paid: the whole total lands in the platform account.

    The order row is locked and its state is checked again under the lock, so
    two payment callbacks arriving together cannot both credit the platform.
    The ledger's unique reference is the second line of defence.
    """
    if method:
        method = resolve_payment_method(method)
    ref = f"order:{order.id}:payment"

    with db_transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status != Order.Status.NEW:
            raise ValidationError(
                {"order": f"Order is '{locked.status}', it cannot be paid again."}
            )

        payment = order.payments.filter(status=Payment.Status.PENDING).order_by("id").first()
        if payment is None:
            payment = Payment.objects.create(
                order=order, amount=locked.total, method=resolve_payment_method(None)
            )

        # no method passed: honour what the order was created with, if allowed
        if method is None:
            method = (
                payment.method
                if payment.method in allowed_payment_methods()
                else resolve_payment_method(None)
            )
        payment.method = method
        payment.status = Payment.Status.PAID
        payment.provider_reference = provider_reference
        payment.paid_at = timezone.now()
        payment.save()

        platform_wallet().credit(
            locked.total,
            Transaction.Kind.ORDER_PAYMENT,
            order=locked,
            note=f"Buyer payment for order #{locked.id}",
            reference=ref,
        )

        locked.status = Order.Status.PAID
        locked.paid_at = timezone.now()
        locked.save(update_fields=["status", "paid_at", "updated_at"])

        deadline = timezone.now() + accept_timeout()
        locked.sub_orders.filter(status=SubOrder.Status.NEW).update(
            status=SubOrder.Status.PAID, accept_deadline=deadline, updated_at=timezone.now()
        )

    order.refresh_from_db()
    return payment


# ---------------------------------------------------------------------------
# The state machine
# ---------------------------------------------------------------------------


def refresh_order_status(order: Order) -> str:
    """Order status is the least advanced live slice; all-closed means closed."""
    active = [s for s in order.sub_orders.all() if s.status not in VOID]
    if not active:
        new_status = Order.Status.CANCELLED
    else:
        stages = [s.stage for s in active]
        if all(stage == len(SubOrder.FLOW) - 1 for stage in stages):
            new_status = Order.Status.CLOSED_AFTER_RATING
        else:
            new_status = SubOrder.FLOW[min(stages)]
    if order.status != new_status:
        order.status = new_status
        order.save(update_fields=["status", "updated_at"])
    return order.status


def _next_status(current):
    flow = SubOrder.FLOW
    try:
        index = flow.index(SubOrder.Status(current))
    except ValueError:
        raise ValidationError({"status": f"'{current}' is not part of the order flow."})
    if index == len(flow) - 1:
        raise ValidationError({"status": "This sub-order is already finished."})
    return flow[index + 1]


def next_sub_order_status(sub_order: SubOrder):
    """The one state a sub-order may move to next (public wrapper for views)."""
    return _next_status(sub_order.status)


def set_sub_order_status(sub_order: SubOrder, new_status: str):
    """Move a sub-order exactly one step forward, applying the side effects."""
    new_status = SubOrder.Status(new_status)
    if sub_order.status in VOID:
        raise ValidationError({"status": "A rejected or refunded sub-order cannot move."})
    expected = _next_status(sub_order.status)
    if new_status != expected:
        raise ValidationError(
            {"status": f"Cannot go from '{sub_order.status}' to '{new_status}'. "
                       f"Next step is '{expected}'."}
        )

    if new_status == SubOrder.Status.ACCEPTED:
        require_verified_store(sub_order.store)

    now = timezone.now()
    order = sub_order.order
    with db_transaction.atomic():
        sub_order.status = new_status
        fields = ["status", "updated_at"]
        if new_status == SubOrder.Status.ACCEPTED:
            sub_order.accepted_at = now
            fields.append("accepted_at")
        elif new_status == SubOrder.Status.READY:
            sub_order.ready_at = now
            fields.append("ready_at")
        elif new_status == SubOrder.Status.WITH_DRIVER:
            delivery = getattr(order, "delivery", None)
            if delivery is None or delivery.driver_id is None:
                raise ValidationError(
                    {"status": "Assign a driver to the order before the slice goes with them."}
                )
        elif new_status == SubOrder.Status.DELIVERED:
            sub_order.delivered_at = now
            fields.append("delivered_at")
        elif new_status == SubOrder.Status.CLOSED_AFTER_RATING:
            sub_order.closed_at = now
            fields.append("closed_at")
        sub_order.save(update_fields=fields)

        if new_status == SubOrder.Status.DELIVERED:
            release_store_earning(sub_order)

        refresh_order_status(order)
    return sub_order


def advance_sub_order(sub_order: SubOrder, to_status=None):
    """Advance one step, or to an explicit next state."""
    if to_status in (None, ""):
        to_status = _next_status(sub_order.status)
    return set_sub_order_status(sub_order, to_status)


def assign_driver(order: Order, driver: User):
    """Platform only: hand the order to a rider, straight past the offers.

    The slices stay `ready` until the rider actually collects them, one store
    at a time (see `mark_delivery_picked_up`). If somebody else is already on
    the trip, this is a reassignment and goes through the handover path.
    """
    if driver.role != User.Role.DRIVER:
        raise ValidationError({"driver": "That user is not a driver."})
    require_verified_driver(driver)
    if order.status in (Order.Status.DELIVERED, Order.Status.CLOSED_AFTER_RATING, Order.Status.CANCELLED):
        raise ValidationError({"order": f"Order is '{order.status}'."})

    active = [s for s in order.sub_orders.all() if s.status not in VOID]
    if not active:
        raise ValidationError({"order": "Nothing left to deliver on this order."})

    existing = getattr(order, "delivery", None)
    if existing is not None and existing.driver_id and existing.driver_id != driver.id:
        return reassign_delivery(existing, driver, reason="assigned by the platform")

    not_ready = [s for s in active if s.status != SubOrder.Status.READY]
    if not_ready:
        names = ", ".join(s.store.name for s in not_ready)
        raise ValidationError({"order": f"Still waiting on: {names}."})

    now = timezone.now()
    with db_transaction.atomic():
        delivery, _ = Delivery.objects.get_or_create(
            order=order, defaults={"fee": money(order.delivery_fee)}
        )
        # a live offer to somebody else is moot now
        delivery.offers.filter(status=DeliveryOffer.Status.OFFERED).update(
            status=DeliveryOffer.Status.SUPERSEDED, responded_at=now
        )
        delivery.driver = driver
        delivery.status = Delivery.Status.ASSIGNED
        delivery.assigned_at = now
        delivery.needs_attention = False
        delivery.attention_reason = ""
        delivery.next_offer_at = None
        delivery.save()
    return delivery


def mark_delivery_picked_up(delivery: Delivery, sub_order: SubOrder | None = None):
    """The rider collected from one store, or from every store that is ready.

    Each slice moves to `with_driver` on its own pickup, so the buyer sees the
    truth when one shop is still packing. The delivery itself only counts as
    picked up once nothing is left waiting at a store, and the order only
    reaches `with_driver` at that point (order status follows its slowest
    slice).
    """
    if delivery.driver_id is None:
        raise ValidationError({"delivery": "Assign a driver before picking up."})
    require_verified_driver(delivery.driver)
    if delivery.status not in (
        Delivery.Status.PENDING,
        Delivery.Status.ASSIGNED,
        Delivery.Status.PICKED_UP,
    ):
        raise ValidationError({"delivery": f"Delivery is '{delivery.status}'."})

    live = [s for s in delivery.order.sub_orders.all() if s.status not in VOID]
    if sub_order is not None:
        if sub_order.order_id != delivery.order_id:
            raise ValidationError({"sub_order": "That slice belongs to another order."})
        if sub_order.status == SubOrder.Status.WITH_DRIVER:
            raise ValidationError({"sub_order": "That slice is already picked up."})
        if sub_order.status != SubOrder.Status.READY:
            raise ValidationError(
                {"sub_order": f"That slice is '{sub_order.status}', not ready for pickup."}
            )
        targets = [sub_order]
    else:
        targets = [s for s in live if s.status == SubOrder.Status.READY]
    if not targets:
        raise ValidationError({"delivery": "Nothing left to pick up."})

    now = timezone.now()
    with db_transaction.atomic():
        for sub in targets:
            set_sub_order_status(sub, SubOrder.Status.WITH_DRIVER)
            sub.picked_up_at = now
            sub.save(update_fields=["picked_up_at", "updated_at"])

        waiting = [
            s
            for s in delivery.order.sub_orders.all()
            if s.status not in VOID and s.status != SubOrder.Status.WITH_DRIVER
        ]
        if not waiting:
            delivery.status = Delivery.Status.PICKED_UP
            delivery.picked_up_at = delivery.picked_up_at or now
        delivery.save(update_fields=["status", "picked_up_at", "updated_at"])
    return delivery


def mark_delivery_delivered(delivery: Delivery):
    """Rider dropped the order off: stores get paid, the rider gets paid."""
    if delivery.status not in (Delivery.Status.ASSIGNED, Delivery.Status.PICKED_UP):
        raise ValidationError({"delivery": f"Delivery is '{delivery.status}'."})
    if delivery.driver_id is None:
        raise ValidationError({"delivery": "That trip has no rider."})

    order = delivery.order
    now = timezone.now()
    with db_transaction.atomic():
        delivery.status = Delivery.Status.DELIVERED
        delivery.delivered_at = now
        delivery.save()

        for sub in order.sub_orders.all():
            # a slice still at the store was collected on the way out
            if sub.status == SubOrder.Status.READY:
                set_sub_order_status(sub, SubOrder.Status.WITH_DRIVER)
                sub.picked_up_at = sub.picked_up_at or now
                sub.save(update_fields=["picked_up_at", "updated_at"])
            if sub.status == SubOrder.Status.WITH_DRIVER:
                set_sub_order_status(sub, SubOrder.Status.DELIVERED)

        order.delivered_at = now
        order.save(update_fields=["delivered_at", "updated_at"])
        release_rider_earning(delivery)
        refresh_order_status(order)
    return delivery


# ---------------------------------------------------------------------------
# Dispatch: asking riders, one at a time
# ---------------------------------------------------------------------------

#: a rider is busy while one of these is open
LIVE_DELIVERY_STATUSES = (Delivery.Status.ASSIGNED, Delivery.Status.PICKED_UP)


def offer_timeout() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "RIDER_OFFER_TIMEOUT_SECONDS", 120)))


def offer_retry_delay() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "RIDER_OFFER_RETRY_SECONDS", 300)))


def default_rider_rating() -> Decimal:
    """What an unrated rider counts as, so a new rider is not always last."""
    return money(Decimal(getattr(settings, "DEFAULT_RIDER_RATING", Decimal("4.00"))))


def rider_rating(driver: User) -> Decimal:
    """A rider's average score from buyers, or the platform default with none."""
    average = Rating.objects.filter(driver=driver).aggregate(avg=Avg("score"))["avg"]
    if average is None:
        return default_rider_rating()
    return money(Decimal(average))


def live_deliveries_for(driver: User) -> int:
    return Delivery.objects.filter(driver=driver, status__in=LIVE_DELIVERY_STATUSES).count()


def ranked_riders(order: Order, exclude_ids=()) -> list:
    """The riders who could take this order, best first.

    Eligible means: a driver, active, verified, available, and in the order's
    city. Ranked by rating (highest first), then by how many live trips they
    already hold (fewest first), then by experience, then by id so the order is
    stable between calls.
    """
    exclude = {i for i in exclude_ids if i}
    profiles = (
        DriverProfile.objects.filter(
            user__role=User.Role.DRIVER,
            user__is_active=True,
            user__city=order.city,
            verification_status=VerificationStatus.VERIFIED,
            is_available=True,
        )
        .exclude(user_id__in=exclude)
        .select_related("user")
        .annotate(
            rating_avg=Avg("user__driver_ratings__score"),
            rating_count=Count("user__driver_ratings", distinct=True),
            live_count=Count(
                "user__deliveries",
                filter=Q(user__deliveries__status__in=LIVE_DELIVERY_STATUSES),
                distinct=True,
            ),
            done_count=Count(
                "user__deliveries",
                filter=Q(user__deliveries__status=Delivery.Status.DELIVERED),
                distinct=True,
            ),
        )
    )

    rows = []
    for profile in profiles:
        rating = (
            money(Decimal(profile.rating_avg))
            if profile.rating_avg is not None
            else default_rider_rating()
        )
        rows.append(
            {
                "driver_id": profile.user_id,
                "name": profile.user.full_name or profile.user.phone,
                "phone": profile.user.phone,
                "vehicle": profile.vehicle,
                "vehicle_plate": profile.vehicle_plate,
                "photo_url": (
                    f"/api/riders/{profile.user_id}/photo/" if profile.photo else None
                ),
                "rating": rating,
                "rating_count": profile.rating_count,
                "live_deliveries": profile.live_count,
                "deliveries_done": profile.done_count,
            }
        )
    rows.sort(
        key=lambda row: (
            -row["rating"],
            row["live_deliveries"],
            -row["deliveries_done"],
            row["driver_id"],
        )
    )
    return rows


def live_offer_for(delivery: Delivery):
    return delivery.offers.filter(status=DeliveryOffer.Status.OFFERED).first()


def offer_next_rider(delivery: Delivery, exclude_ids=(), round_no=None):
    """Ask the best rider who has not been asked yet in this pass.

    Returns the new offer, or None when this pass is spent: then the trip waits
    out a pause and a new pass starts, so the order is never dropped.
    """
    if delivery.driver_id:
        raise ValidationError({"delivery": "A rider already has this trip."})

    now = timezone.now()
    round_no = round_no or max(delivery.offer_round, 1)
    asked = set(delivery.offers.filter(round=round_no).values_list("driver_id", flat=True))
    asked |= {i for i in exclude_ids if i}
    candidates = ranked_riders(delivery.order, exclude_ids=asked)

    if not candidates:
        delivery.offer_round = round_no + 1
        delivery.next_offer_at = now + offer_retry_delay()
        delivery.needs_attention = True
        delivery.attention_reason = (
            "No rider left in this pass: everyone declined or timed out. "
            "The same riders are asked again after the pause."
        )
        delivery.save(
            update_fields=[
                "offer_round",
                "next_offer_at",
                "needs_attention",
                "attention_reason",
                "updated_at",
            ]
        )
        return None

    top = candidates[0]
    with db_transaction.atomic():
        delivery.offers.filter(status=DeliveryOffer.Status.OFFERED).update(
            status=DeliveryOffer.Status.SUPERSEDED, responded_at=now
        )
        offer = DeliveryOffer.objects.create(
            delivery=delivery,
            driver_id=top["driver_id"],
            round=round_no,
            rank=len(asked) + 1,
            rating_snapshot=top["rating"],
            live_deliveries_snapshot=top["live_deliveries"],
            expires_at=now + offer_timeout(),
        )
        delivery.offer_round = round_no
        delivery.next_offer_at = None
        delivery.needs_attention = False
        delivery.attention_reason = ""
        delivery.save(
            update_fields=[
                "offer_round",
                "next_offer_at",
                "needs_attention",
                "attention_reason",
                "updated_at",
            ]
        )
    return offer


def start_dispatch(order: Order, by: User | None = None) -> Delivery:
    """Open the trip for an order whose slices are all ready and ask the best rider."""
    if order.status in (
        Order.Status.DELIVERED,
        Order.Status.CLOSED_AFTER_RATING,
        Order.Status.CANCELLED,
    ):
        raise ValidationError({"order": f"Order is '{order.status}'."})
    active = [s for s in order.sub_orders.all() if s.status not in VOID]
    if not active:
        raise ValidationError({"order": "Nothing left to deliver on this order."})
    not_ready = [s for s in active if s.status != SubOrder.Status.READY]
    if not_ready:
        names = ", ".join(s.store.name for s in not_ready)
        raise ValidationError({"order": f"Still waiting on: {names}."})

    now = timezone.now()
    delivery, _ = Delivery.objects.get_or_create(
        order=order, defaults={"fee": money(order.delivery_fee)}
    )
    if delivery.driver_id:
        raise ValidationError({"order": "A rider already has this order."})
    if live_offer_for(delivery):
        return delivery
    if delivery.next_offer_at and delivery.next_offer_at > now:
        return delivery
    offer_next_rider(delivery, round_no=max(delivery.offer_round, 1))
    delivery.refresh_from_db()
    return delivery


def accept_offer(offer: DeliveryOffer, driver: User) -> Delivery:
    """The rider takes the trip. The first answer wins and the trip is theirs."""
    if offer.driver_id != driver.id:
        raise ValidationError({"offer": "That offer is not yours."})

    now = timezone.now()
    problem = ""
    with db_transaction.atomic():
        locked = DeliveryOffer.objects.select_for_update().get(pk=offer.pk)
        delivery = Delivery.objects.select_for_update().get(pk=locked.delivery_id)
        if locked.status != DeliveryOffer.Status.OFFERED:
            problem = f"That offer is '{locked.status}'."
        elif locked.expires_at <= now:
            locked.status = DeliveryOffer.Status.EXPIRED
            locked.responded_at = now
            locked.save(update_fields=["status", "responded_at", "updated_at"])
            problem = "That offer ran out of time."
        elif delivery.driver_id:
            locked.status = DeliveryOffer.Status.SUPERSEDED
            locked.responded_at = now
            locked.save(update_fields=["status", "responded_at", "updated_at"])
            problem = "Another rider already took this trip."
        else:
            require_verified_driver(driver)
            locked.status = DeliveryOffer.Status.ACCEPTED
            locked.responded_at = now
            locked.save(update_fields=["status", "responded_at", "updated_at"])
            delivery.offers.filter(status=DeliveryOffer.Status.OFFERED).exclude(
                pk=locked.pk
            ).update(status=DeliveryOffer.Status.SUPERSEDED, responded_at=now)
            delivery.driver = driver
            delivery.status = Delivery.Status.ASSIGNED
            delivery.assigned_at = now
            delivery.needs_attention = False
            delivery.attention_reason = ""
            delivery.next_offer_at = None
            delivery.save()

    if problem:
        raise ValidationError({"offer": problem})
    return delivery


def decline_offer(offer: DeliveryOffer, driver: User, reason: str = ""):
    """The rider says no. The trip goes straight to the next rider."""
    if offer.driver_id != driver.id:
        raise ValidationError({"offer": "That offer is not yours."})

    now = timezone.now()
    with db_transaction.atomic():
        locked = DeliveryOffer.objects.select_for_update().get(pk=offer.pk)
        if locked.status != DeliveryOffer.Status.OFFERED:
            raise ValidationError({"offer": f"That offer is '{locked.status}'."})
        locked.status = DeliveryOffer.Status.DECLINED
        locked.responded_at = now
        locked.note = (reason or "")[:255]
        locked.save(update_fields=["status", "responded_at", "note", "updated_at"])
        delivery = locked.delivery
        if delivery.driver_id:
            return None
        return offer_next_rider(
            delivery, exclude_ids=[driver.id], round_no=locked.round
        )


def expire_delivery_offers(now=None) -> dict:
    """Timed-out offers move on to the next rider; nobody keeps a silent trip."""
    now = now or timezone.now()
    counts = {"expired": 0, "offered": 0, "waiting": 0}
    stale = DeliveryOffer.objects.filter(
        status=DeliveryOffer.Status.OFFERED, expires_at__lte=now
    ).select_related("delivery")
    for offer in list(stale):
        with db_transaction.atomic():
            offer.status = DeliveryOffer.Status.EXPIRED
            offer.responded_at = now
            offer.save(update_fields=["status", "responded_at", "updated_at"])
            counts["expired"] += 1
            delivery = offer.delivery
            if delivery.driver_id:
                continue
            nxt = offer_next_rider(
                delivery, exclude_ids=[offer.driver_id], round_no=offer.round
            )
            if nxt is None:
                counts["waiting"] += 1
            else:
                counts["offered"] += 1
    return counts


def dispatch_ready_orders(now=None) -> dict:
    """Scheduler tick: start trips that have no rider, wake passes that paused."""
    now = now or timezone.now()
    started = 0
    ready = Order.objects.filter(status=Order.Status.READY).select_related("city")
    for order in ready:
        delivery = getattr(order, "delivery", None)
        if delivery is not None:
            if delivery.driver_id or live_offer_for(delivery):
                continue
            if delivery.next_offer_at and delivery.next_offer_at > now:
                continue
        try:
            start_dispatch(order)
            started += 1
        except ValidationError:
            continue
    return {"started": started}


def reassign_delivery(
    delivery: Delivery, new_driver: User, by: User | None = None, reason: str = ""
) -> Delivery:
    """Hand a live trip to another rider, mid-trip included.

    The delivery fee is only posted when the trip is delivered, so a handover
    before that moves the fee with the trip: the old rider's wallet never moved
    and the new rider is paid once. A handover row keeps both histories honest.
    """
    if delivery.status in (Delivery.Status.DELIVERED, Delivery.Status.CANCELLED):
        raise ValidationError({"delivery": f"Delivery is '{delivery.status}'."})
    if delivery.driver_id is None:
        raise ValidationError({"delivery": "That trip has no rider yet; assign one instead."})
    if new_driver.role != User.Role.DRIVER:
        raise ValidationError({"driver": "That user is not a driver."})
    require_verified_driver(new_driver)
    if new_driver.id == delivery.driver_id:
        raise ValidationError({"driver": "That rider already has this trip."})

    old_driver = delivery.driver
    now = timezone.now()
    was_picked_up = delivery.status == Delivery.Status.PICKED_UP
    with db_transaction.atomic():
        delivery.offers.filter(
            driver=old_driver, status=DeliveryOffer.Status.ACCEPTED
        ).update(status=DeliveryOffer.Status.REASSIGNED, responded_at=now)
        delivery.offers.filter(status=DeliveryOffer.Status.OFFERED).update(
            status=DeliveryOffer.Status.SUPERSEDED, responded_at=now
        )
        DeliveryHandover.objects.create(
            delivery=delivery,
            from_driver=old_driver,
            to_driver=new_driver,
            by=by,
            reason=(reason or "")[:255],
            was_picked_up=was_picked_up,
        )
        delivery.driver = new_driver
        delivery.assigned_at = now
        delivery.reassigned_at = now
        delivery.needs_attention = False
        delivery.attention_reason = ""
        delivery.next_offer_at = None
        delivery.save()
    return delivery


def close_order_after_rating(order: Order):
    """Buyer rated: the delivered slices are finished."""
    if not order.ratings.exists():
        raise ValidationError({"order": "An order closes after it has been rated."})
    with db_transaction.atomic():
        for sub in order.sub_orders.all():
            if sub.status == SubOrder.Status.DELIVERED:
                set_sub_order_status(sub, SubOrder.Status.CLOSED_AFTER_RATING)
        order.closed_at = timezone.now()
        order.save(update_fields=["closed_at", "updated_at"])
        refresh_order_status(order)
    return order


# ---------------------------------------------------------------------------
# Rejection, refunds, timeouts
# ---------------------------------------------------------------------------


def reject_sub_order(sub_order: SubOrder, reason=""):
    """The store said no (or ran out of time).

    That slice is refunded and the rest of the order carries on.
    """
    if sub_order.status in VOID:
        raise ValidationError({"status": "This sub-order is already void."})
    if sub_order.status not in (SubOrder.Status.NEW, SubOrder.Status.PAID, SubOrder.Status.ACCEPTED):
        raise ValidationError(
            {"status": f"Too late to reject: the slice is already '{sub_order.status}'."}
        )

    order = sub_order.order
    refund = money(sub_order.goods_total)
    was_paid = order.status != Order.Status.NEW

    with db_transaction.atomic():
        sub_order.status = SubOrder.Status.REFUNDED
        sub_order.refunded_amount = refund if was_paid else ZERO
        sub_order.rejection_reason = reason or "Rejected by store"
        sub_order.save(update_fields=["status", "refunded_amount", "rejection_reason", "updated_at"])

        if was_paid and refund > ZERO:
            Payment.objects.create(
                order=order,
                method=(order.payments.order_by("id").first().method if order.payments.exists() else Payment.Method.CASH),
                status=Payment.Status.REFUNDED,
                amount=refund,
                note=f"Refund for {sub_order.store.name}: {sub_order.rejection_reason}",
                paid_at=timezone.now(),
            )
            platform_wallet().debit(
                refund,
                Transaction.Kind.REFUND,
                order=order,
                note=f"Refund of {sub_order.store.name} slice on order #{order.id}",
                reference=f"suborder:{sub_order.id}:refund",
            )
            order.refunded_total = money(order.refunded_total + refund)
            order.save(update_fields=["refunded_total", "updated_at"])
            _reverse_store_earning(sub_order)

        remaining = [s for s in order.sub_orders.all() if s.status not in VOID]
        if not remaining and was_paid:
            # nothing left: the fees go back too
            extra = money(order.total - order.refunded_total)
            if extra > ZERO:
                platform_wallet().debit(
                    extra,
                    Transaction.Kind.REFUND,
                    order=order,
                    note=f"Fees refunded on cancelled order #{order.id}",
                    reference=f"order:{order.id}:cancel_refund",
                )
                Payment.objects.create(
                    order=order,
                    method=Payment.Method.CASH,
                    status=Payment.Status.REFUNDED,
                    amount=extra,
                    note="Delivery and platform fee refunded",
                    paid_at=timezone.now(),
                )
                order.refunded_total = money(order.refunded_total + extra)
                order.save(update_fields=["refunded_total", "updated_at"])

        refresh_order_status(order)
    return sub_order


def expire_stale_sub_orders(now=None) -> int:
    """Reject slices whose store never answered before the deadline."""
    now = now or timezone.now()
    stale = SubOrder.objects.filter(
        status__in=[SubOrder.Status.NEW, SubOrder.Status.PAID], accept_deadline__lt=now
    ).select_related("store", "order")
    count = 0
    for sub in stale:
        reject_sub_order(sub, reason="Store did not respond in time")
        count += 1
    return count


# ---------------------------------------------------------------------------
# Ledger movements
# ---------------------------------------------------------------------------


def _already_posted(reference: str) -> bool:
    return Transaction.objects.filter(reference=reference).exists()


def release_store_earning(sub_order: SubOrder):
    """Move the store's goods money out of the platform account into its wallet."""
    ref = f"suborder:{sub_order.id}:store_earning"
    if _already_posted(ref):
        return None
    amount = money(sub_order.goods_total - sub_order.refunded_amount)
    if amount <= ZERO:
        return None
    with db_transaction.atomic():
        platform_wallet().debit(
            amount,
            Transaction.Kind.STORE_EARNING,
            order=sub_order.order,
            note=f"Earning for {sub_order.store.name} on order #{sub_order.order_id}",
            reference=ref + ":platform",
        )
        return wallet_for(sub_order.store.owner).credit(
            amount,
            Transaction.Kind.STORE_EARNING,
            order=sub_order.order,
            note=f"Order #{sub_order.order_id}",
            reference=ref,
        )


def _reverse_store_earning(sub_order: SubOrder):
    ref = f"suborder:{sub_order.id}:store_earning"
    original = Transaction.objects.filter(reference=ref).first()
    if original is None:
        return None
    amount = original.amount
    reversal = ref + ":reversal"
    if _already_posted(reversal):
        return None
    with db_transaction.atomic():
        wallet_for(sub_order.store.owner).debit(
            amount,
            Transaction.Kind.REFUND,
            order=sub_order.order,
            note=f"Reversal for {sub_order.store.name} on order #{sub_order.order_id}",
            reference=reversal,
        )
        platform_wallet().credit(
            amount,
            Transaction.Kind.REFUND,
            order=sub_order.order,
            note=f"Reversal back to platform for order #{sub_order.order_id}",
            reference=reversal + ":platform",
        )
    return amount


def release_rider_earning(delivery: Delivery):
    """The delivery fee belongs to the rider once the order is delivered."""
    if delivery.driver_id is None:
        return None
    ref = f"delivery:{delivery.id}:rider_earning"
    if _already_posted(ref):
        return None
    amount = money(delivery.fee)
    if amount <= ZERO:
        return None
    with db_transaction.atomic():
        platform_wallet().debit(
            amount,
            Transaction.Kind.RIDER_EARNING,
            order=delivery.order,
            note=f"Delivery fee for order #{delivery.order_id}",
            reference=ref + ":platform",
        )
        return wallet_for(delivery.driver).credit(
            amount,
            Transaction.Kind.RIDER_EARNING,
            order=delivery.order,
            note=f"Delivery for order #{delivery.order_id}",
            reference=ref,
        )


def prepare_settlements(minimum=None, now=None) -> dict:
    """Open a pending settlement for every wallet that is owed money.

    Nothing is paid here. A pending settlement is the payout list a human works
    through, or a later bank integration pays; `settle_wallet` is what marks one
    paid, and that is the call which moves the money. Marking a settlement paid
    without moving anything would make the ledger say something untrue.
    """
    now = now or timezone.now()
    minimum = money(Decimal(minimum if minimum is not None else settings.SETTLEMENT_MINIMUM_EGP))
    platform_id = platform_user().id
    opened, total = 0, ZERO
    for wallet in Wallet.objects.select_related("user").filter(balance__gte=minimum):
        if wallet.user_id == platform_id:
            continue
        if Settlement.objects.filter(
            payee=wallet.user, status=Settlement.Status.PENDING
        ).exists():
            continue
        amount = money(wallet.balance)
        Settlement.objects.create(
            payee=wallet.user,
            amount=amount,
            status=Settlement.Status.PENDING,
            period_end=now,
            reference=f"weekly:{now.date().isoformat()}",
        )
        opened += 1
        total += amount
    return {"opened": opened, "total": money_str(total)}


def settle_wallet(user: User, note=""):
    """Pay a store or rider out: clear the wallet into a Settlement."""
    wallet = wallet_for(user)
    if wallet.balance <= ZERO:
        raise ValidationError({"wallet": "Nothing to pay out."})
    amount = money(wallet.balance)
    with db_transaction.atomic():
        settlement = Settlement.objects.create(
            payee=user,
            amount=amount,
            status=Settlement.Status.PAID,
            period_end=timezone.now(),
            paid_at=timezone.now(),
        )
        wallet.debit(
            amount,
            Transaction.Kind.PAYOUT,
            note=note or f"Settlement #{settlement.id}",
            reference=f"settlement:{settlement.id}",
        )
    return settlement


# ---------------------------------------------------------------------------
# Verification: who may trade on the platform
# ---------------------------------------------------------------------------


def store_is_verified(store: Store) -> bool:
    return store.verification_status == VerificationStatus.VERIFIED


def driver_profile_for(user: User, create: bool = True) -> DriverProfile | None:
    """The rider's profile. A rider with no profile counts as not verified."""
    if user is None or user.role != User.Role.DRIVER:
        return None
    if create:
        profile, _ = DriverProfile.objects.get_or_create(user=user)
        return profile
    return DriverProfile.objects.filter(user=user).first()


def driver_is_verified(user: User) -> bool:
    profile = driver_profile_for(user, create=False)
    return bool(profile and profile.is_verified)


def require_verified_store(store: Store) -> None:
    if not store_is_verified(store):
        raise ValidationError(
            {
                "store": f"متجر «{store.name}» لسه تحت المراجعة. "
                "مش هينشر منتجات ولا يستقبل طلبات غير بعد التفعيل."
            }
        )


def require_verified_driver(user: User) -> None:
    if not driver_is_verified(user):
        raise ValidationError(
            {"driver": "حساب المندوب لسه تحت المراجعة، مش هيتعيّن له طلب غير بعد التفعيل."}
        )


def accepted_policies(user: User) -> set:
    return set(
        PolicyAcceptance.objects.filter(user=user).values_list("policy__slug", flat=True)
    )


def require_policy_acceptance(user: User, audience: str) -> None:
    """A seller or a rider must have accepted their own terms."""
    needed = Policy.objects.filter(is_active=True, audience=audience)
    accepted = accepted_policies(user)
    missing = [p for p in needed if p.slug not in accepted]
    if missing:
        titles = "، ".join(p.title_ar for p in missing)
        raise ValidationError({"policies": f"لازم توافق على {titles} قبل التفعيل."})


def _checks_for(store=None, driver=None):
    return VerificationCheck.objects.filter(
        **({"store": store} if store is not None else {"driver": driver})
    )


def check_state(store=None, driver=None) -> list:
    """Every required check with whether it is there, and how long it lasts.

    The document is never stored: only the reference the admin wrote down and
    the dates. A missing or expired check is what holds verification back.
    """
    required = (
        VerificationCheck.REQUIRED_FOR_STORE
        if store is not None
        else VerificationCheck.REQUIRED_FOR_DRIVER
    )
    latest = {}
    for check in _checks_for(store=store, driver=driver).order_by("checked_at", "id"):
        latest[check.kind] = check  # last one wins, so a renewal replaces the old one

    rows = []
    for kind in required:
        check = latest.get(kind)
        rows.append(
            {
                "kind": kind,
                "label": VerificationCheck.Kind(kind).label,
                "present": check is not None,
                "reference": check.reference if check else "",
                "checked_at": check.checked_at if check else None,
                "expires_at": check.expires_at if check else None,
                "expired": bool(check and check.is_expired),
                "days_left": check.days_left if check else None,
                "expiring_soon": bool(check and check.expiring_soon),
            }
        )
    return rows


def missing_checks(store=None, driver=None) -> list:
    return [row["kind"] for row in check_state(store=store, driver=driver) if not row["present"]]


def require_checks(store=None, driver=None) -> None:
    """Refuse verification while a required check is missing or out of date."""
    rows = check_state(store=store, driver=driver)
    problems = []
    for row in rows:
        if not row["present"]:
            problems.append(f"{row['label']} - مش متسجل")
        elif row["expired"]:
            problems.append(f"{row['label']} - منتهي في {row['expires_at']}")
    if problems:
        raise ValidationError({"checks": "ناقص قبل التفعيل: " + "، ".join(problems)})


def record_verification_check(
    kind: str,
    reference: str,
    store: Store = None,
    driver: User = None,
    checked_at=None,
    expires_at=None,
    by: User = None,
    note: str = "",
) -> VerificationCheck:
    """Write down one check the platform team made. No document, just the facts."""
    kind = VerificationCheck.Kind(kind)
    if (store is None) == (driver is None):
        raise ValidationError({"target": "A check belongs to one store or one rider."})
    if store is not None and kind not in VerificationCheck.REQUIRED_FOR_STORE:
        raise ValidationError({"kind": "That check does not apply to a store."})
    if driver is not None and kind not in VerificationCheck.REQUIRED_FOR_DRIVER:
        raise ValidationError({"kind": "That check does not apply to a rider."})
    if not (reference or "").strip():
        raise ValidationError({"reference": "اكتب رقم أو مرجع الشهادة."})

    return VerificationCheck.objects.create(
        store=store,
        driver=driver,
        kind=kind,
        reference=reference.strip(),
        checked_at=checked_at or timezone.localdate(),
        expires_at=expires_at,
        checked_by=by if (by and by.is_authenticated) else None,
        note=(note or "").strip(),
    )


def missing_store_details(store: Store) -> list:
    """The seller's contracting details the buyer must be able to see."""
    fields = {
        "phone": "رقم تليفون المحل",
        "email": "إيميل المحل",
        "address_text": "عنوان المحل",
        "commercial_register_no": "رقم السجل التجاري",
        "tax_card_no": "رقم البطاقة الضريبية",
    }
    return [label for field, label in fields.items() if not getattr(store, field, "")]


def require_store_details(store: Store) -> None:
    missing = missing_store_details(store)
    if missing:
        raise ValidationError(
            {"store": "ناقص قبل التفعيل (بيظهر للمشتري قبل الشراء): " + "، ".join(missing)}
        )


def set_store_verification(store: Store, status: str, reason: str = "", by: User = None) -> Store:
    """Verify, reject or send a store back to review.

    Verification needs the seller terms accepted and both checks on record
    (commercial register, shop visit), and it is refused naming what is missing.
    """
    status = VerificationStatus(status)
    if status == VerificationStatus.VERIFIED:
        require_policy_acceptance(store.owner, Policy.Audience.SELLER)
        require_checks(store=store)
        require_store_details(store)

    store.verification_status = status
    store.verification_reason = (reason or "").strip()
    if status == VerificationStatus.VERIFIED:
        store.verified_at = timezone.now()
        store.verified_by = by if (by and by.is_authenticated) else None
    else:
        store.verified_at = None
        store.verified_by = None
    store.save(
        update_fields=[
            "verification_status",
            "verification_reason",
            "verified_at",
            "verified_by",
            "updated_at",
        ]
    )
    document = document_for(store.owner)
    if document is not None:
        mark_document_reviewed(
            document, accepted=(status == VerificationStatus.VERIFIED), by=by, note=reason
        )
    return store


def set_driver_verification(user: User, status: str, reason: str = "", by: User = None) -> DriverProfile:
    """The same review for a rider: rider terms accepted and a police clearance."""
    if user.role != User.Role.DRIVER:
        raise ValidationError({"driver": "That user is not a driver."})
    status = VerificationStatus(status)
    profile = driver_profile_for(user)
    if status == VerificationStatus.VERIFIED:
        require_policy_acceptance(user, Policy.Audience.RIDER)
        require_checks(driver=user)
        require_driver_profile(profile)

    profile = profile or driver_profile_for(user)
    profile.verification_status = status
    profile.verification_reason = (reason or "").strip()
    if status == VerificationStatus.VERIFIED:
        profile.verified_at = timezone.now()
        profile.verified_by = by if (by and by.is_authenticated) else None
    else:
        profile.verified_at = None
        profile.verified_by = None
    profile.save(
        update_fields=[
            "verification_status",
            "verification_reason",
            "verified_at",
            "verified_by",
            "updated_at",
        ]
    )
    document = document_for(user)
    if document is not None:
        mark_document_reviewed(
            document, accepted=(status == VerificationStatus.VERIFIED), by=by, note=reason
        )
    return profile


def document_payload(user: User) -> dict | None:
    """What the owner may know about their own paper. Never a URL."""
    document = document_for(user)
    if document is None:
        return None
    return {
        "kind": document.kind,
        "kind_label": document.get_kind_display(),
        "original_name": document.original_name,
        "uploaded_at": document.uploaded_at,
        "review": document.review,
        "review_note": document.review_note,
        "has_file": document.has_file,
        "purged_at": document.purged_at,
    }


def verification_payload(user: User) -> dict:
    """What the app shows a seller or a rider about their own review state.

    State, the reason if it was refused, the checks with their expiry, what is
    still missing, and which checks run out soon.
    """
    base = {
        "role": user.role,
        "status": None,
        "reason": "",
        "verified_at": None,
        "checks": [],
        "missing": [],
        "expiring": [],
    }
    if user.role == User.Role.SELLER:
        store = Store.objects.filter(owner=user).first()
        if store is None:
            return base
        checks = check_state(store=store)
        base.update(
            {
                "store_id": store.id,
                "store_name": store.name,
                "status": store.verification_status,
                "reason": store.verification_reason,
                "verified_at": store.verified_at,
                "checks": checks,
                "missing": [row["kind"] for row in checks if not row["present"]],
                "expiring": [row for row in checks if row["expiring_soon"] or row["expired"]],
                "document": document_payload(user),
            }
        )
        return base

    if user.role == User.Role.DRIVER:
        profile = driver_profile_for(user, create=False)
        if profile is None:
            base["status"] = VerificationStatus.PENDING
            base["missing"] = list(VerificationCheck.REQUIRED_FOR_DRIVER)
            base["document"] = document_payload(user)
            return base
        checks = check_state(driver=user)
        base.update(
            {
                "status": profile.verification_status,
                "reason": profile.verification_reason,
                "verified_at": profile.verified_at,
                "vehicle": profile.vehicle,
                "checks": checks,
                "missing": [row["kind"] for row in checks if not row["present"]],
                "expiring": [row for row in checks if row["expiring_soon"] or row["expired"]],
                "document": document_payload(user),
            }
        )
        return base

    return base


# ---------------------------------------------------------------------------
# Policies and reports
# ---------------------------------------------------------------------------


def accept_policy(user: User, policy: Policy, ip_address=None) -> PolicyAcceptance:
    acceptance, _ = PolicyAcceptance.objects.update_or_create(
        user=user,
        policy=policy,
        defaults={
            "version": policy.version,
            "accepted_at": timezone.now(),
            "ip_address": ip_address,
        },
    )
    return acceptance


def resolve_report(report: Report, action: str, by: User = None, note: str = "") -> Report:
    """Work one report: unpublish the product, suspend the store, or dismiss it."""
    action = Report.Action(action)
    if report.state != Report.State.OPEN and action != Report.Action.DISMISS:
        raise ValidationError({"state": "This report was already handled."})

    with db_transaction.atomic():
        if action == Report.Action.UNPUBLISH_PRODUCT:
            if report.product_id is None:
                raise ValidationError({"action": "That report is not about a product."})
            Product.objects.filter(pk=report.product_id).update(is_available=False)
            report.state = Report.State.ACTIONED
        elif action == Report.Action.SUSPEND_STORE:
            store_id = report.store_id or (report.product.store_id if report.product_id else None)
            if store_id is None:
                raise ValidationError({"action": "That report is not about a store."})
            Store.objects.filter(pk=store_id).update(is_active=False)
            report.state = Report.State.ACTIONED
        else:
            report.state = Report.State.DISMISSED

        report.action_taken = action
        report.resolution_note = (note or "").strip()
        report.handled_by = by if (by and by.is_authenticated) else None
        report.handled_at = timezone.now()
        report.save(
            update_fields=[
                "state",
                "action_taken",
                "resolution_note",
                "handled_by",
                "handled_at",
                "updated_at",
            ]
        )
    return report


# ---------------------------------------------------------------------------
# Verification documents (private)
# ---------------------------------------------------------------------------


def document_for(user: User):
    return VerificationDocument.objects.filter(user=user).first()


def save_verification_document(user: User, uploaded_file, kind: str) -> VerificationDocument:
    """Store one document per account. A new upload replaces the old one."""
    from .documents import validate_document

    if user.role not in (User.Role.SELLER, User.Role.DRIVER):
        raise ValidationError({"document": "Only a seller or a rider uploads a document."})
    kind = VerificationDocument.Kind(kind)
    validate_document(uploaded_file)

    document = document_for(user)
    if document is None:
        document = VerificationDocument(user=user)

    if document.file:
        # the previous paper goes now, not later: one current document per account
        try:
            document.file.delete(save=False)
        except FileNotFoundError:
            pass

    document.kind = kind
    document.file = uploaded_file
    document.original_name = (getattr(uploaded_file, "name", "") or "")[:255]
    document.content_type = getattr(uploaded_file, "content_type", "") or ""
    document.byte_size = getattr(uploaded_file, "size", 0) or 0
    document.uploaded_at = timezone.now()
    document.review = VerificationDocument.Review.PENDING
    document.review_note = ""
    document.reviewed_by = None
    document.reviewed_at = None
    document.purged_at = None
    document.save()
    return document


def mark_document_reviewed(
    document: VerificationDocument, accepted: bool, by: User = None, note: str = ""
) -> VerificationDocument:
    """Record the admin's decision on the paper itself, next to the account's."""
    document.review = (
        VerificationDocument.Review.ACCEPTED if accepted else VerificationDocument.Review.REJECTED
    )
    document.review_note = (note or "").strip()
    document.reviewed_by = by if (by and by.is_authenticated) else None
    document.reviewed_at = timezone.now()
    document.save(
        update_fields=["review", "review_note", "reviewed_by", "reviewed_at", "updated_at"]
    )
    return document


def _account_verified_at(user: User):
    """When this account was verified, whichever side it is on."""
    if user.role == User.Role.SELLER:
        store = Store.objects.filter(owner=user).first()
        return store.verified_at if store else None
    profile = driver_profile_for(user, create=False)
    return profile.verified_at if profile else None


def purge_verification_documents(now=None) -> dict:
    """Delete the bytes of documents whose account was verified a week ago.

    Idempotent: a second run finds nothing to do, and the metadata row is kept
    either way. Nothing calls this automatically; it is a scheduled command.
    """
    from .documents import delete_document_file

    now = now or timezone.now()
    retention = int(getattr(settings, "VERIFICATION_DOCUMENT_RETENTION_DAYS", 7))
    cutoff = now - timedelta(days=retention)

    deleted, kept, failed = 0, 0, []
    for document in VerificationDocument.objects.exclude(file="").select_related("user"):
        verified_at = _account_verified_at(document.user)
        if verified_at is None or verified_at > cutoff:
            kept += 1
            continue
        try:
            if delete_document_file(document):
                deleted += 1
            else:
                kept += 1
        except OSError as exc:  # storage trouble: leave the row for the next run
            failed.append(f"{document.pk}: {exc}")
    return {"deleted": deleted, "kept": kept, "failed": failed}


def require_driver_profile(profile: DriverProfile) -> None:
    """A rider fills their own name, vehicle, plate and photo before review."""
    missing = profile.missing_profile_fields
    if missing:
        labels = {
            "full_name": "الاسم بالكامل",
            "vehicle": "نوع المركبة",
            "vehicle_plate": "رقم اللوحة",
            "photo": "صورة شخصية",
        }
        raise ValidationError(
            {"profile": "ناقص قبل التفعيل: " + "، ".join(labels[m] for m in missing)}
        )


def save_driver_profile(user: User, data: dict, photo=None) -> DriverProfile:
    """The rider edits their own card: name, vehicle, plate, photo."""
    from .documents import validate_rider_photo

    if user.role != User.Role.DRIVER:
        raise ValidationError({"profile": "Only a rider has a rider profile."})
    profile = driver_profile_for(user)

    full_name = (data.get("full_name") or "").strip()
    if full_name:
        user.full_name = full_name
        user.save(update_fields=["full_name"])

    for field in ("vehicle", "vehicle_plate"):
        if field in data and data[field] is not None:
            setattr(profile, field, (data[field] or "").strip())

    if photo is not None:
        validate_rider_photo(photo)
        if profile.photo:
            try:
                profile.photo.delete(save=False)
            except FileNotFoundError:
                pass
        profile.photo = photo

    profile.save()
    return profile


def rider_card_for(user: User, order: Order) -> dict | None:
    """The rider's card on one order, for the people on that order only.

    The phone number is shared only while the order is live: once it is
    delivered or closed the card keeps the name, vehicle and plate and drops
    the number.
    """
    delivery = getattr(order, "delivery", None)
    if delivery is None or delivery.driver_id is None:
        return None
    if not can_see_order(user, order):
        return None

    rider = delivery.driver
    profile = driver_profile_for(rider, create=False)
    live = delivery.is_live
    return {
        "id": rider.id,
        "name": rider.full_name or "",
        "vehicle": (profile.vehicle if profile else "") or "",
        "vehicle_plate": (profile.vehicle_plate if profile else "") or "",
        "photo_url": f"/api/riders/{rider.id}/photo/" if (profile and profile.photo) else None,
        "phone": rider.phone if live else None,
        "is_live": live,
        "delivery_id": delivery.id,
        "delivery_status": delivery.status,
    }


def can_see_order(user: User, order: Order) -> bool:
    """Buyer, the order's stores' owners, its rider, or the platform."""
    from .permissions import is_admin, order_participant_ids

    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return is_admin(user) or user.id in order_participant_ids(order)


# ---------------------------------------------------------------------------
# Payment gateways
# ---------------------------------------------------------------------------


def start_payment(order: Order, method: str | None = None, return_url: str = "") -> dict:
    """Open a payment attempt with the active gateway.

    Returns the reference and, when the gateway has one, the URL to send the
    buyer to. The order is not touched here: only a verified callback pays it.
    """
    from .payments import get_provider

    if order.status != Order.Status.NEW:
        raise ValidationError({"order": f"Order is '{order.status}', it cannot be paid."})

    provider = get_provider()
    method = resolve_payment_method(method)
    intent = provider.create_intent(order, method, return_url=return_url)

    payment = Payment.objects.create(
        order=order,
        method=method,
        status=Payment.Status.PENDING,
        amount=order.total,
        provider=provider.name,
        provider_reference=intent.reference,
        checkout_url=intent.checkout_url,
    )
    return {
        "payment_id": payment.id,
        "provider": provider.name,
        "reference": intent.reference,
        "checkout_url": intent.checkout_url,
        "amount": money_str(order.total),
    }


def handle_payment_webhook(provider_name: str, body: bytes, headers: dict) -> dict:
    """A callback from a gateway: verify, remember, then pay at most once.

    The signature is checked first, so an unsigned or wrongly signed body never
    reaches the ledger. The event row is unique per (provider, event_id), so a
    repeat is answered instead of replayed. A success goes through
    `mark_order_paid`, the one locked path that credits the platform.
    """
    from .payments import InvalidSignature, PaymentProviderError, get_provider

    provider = get_provider(provider_name)
    try:
        event = provider.verify_and_parse(body, headers)
    except InvalidSignature as exc:
        raise ValidationError({"signature": str(exc)})
    except PaymentProviderError as exc:
        raise ValidationError({"provider": str(exc)})

    if not event.event_id:
        raise ValidationError({"event_id": "A callback needs an id to be idempotent."})

    order = Order.objects.filter(pk=event.order_id).first()
    record, created = PaymentWebhookEvent.objects.get_or_create(
        provider=event.provider,
        event_id=event.event_id,
        defaults={"order": order, "payload": event.raw},
    )
    if not created:
        return {"status": "duplicate", "event_id": event.event_id, "order": event.order_id}

    if order is None:
        record.outcome = "unknown_order"
        record.processed = True
        record.save(update_fields=["outcome", "processed"])
        raise ValidationError({"order": "That callback names an order we do not have."})

    payment = order.payments.filter(
        provider_reference=event.reference, status=Payment.Status.PENDING
    ).first() or order.payments.filter(status=Payment.Status.PENDING).order_by("-id").first()

    if not event.succeeded:
        if payment is not None:
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=["status"])
        record.outcome = "failed"
        record.processed = True
        record.save(update_fields=["outcome", "processed"])
        return {"status": "failed", "event_id": event.event_id, "order": order.id}

    try:
        mark_order_paid(order, method=payment.method if payment else None,
                        provider_reference=event.reference)
    except ValidationError as exc:
        # already paid by an earlier callback: not an error, just nothing to do
        record.outcome = "already_paid"
        record.processed = True
        record.save(update_fields=["outcome", "processed"])
        return {"status": "already_paid", "event_id": event.event_id, "order": order.id}

    record.outcome = "paid"
    record.processed = True
    record.save(update_fields=["outcome", "processed"])
    return {"status": "paid", "event_id": event.event_id, "order": order.id}


def refund_order(order: Order, amount=None, reason: str = "", by: User = None) -> dict:
    """Give the buyer their money back and reverse the split in the ledger.

    The provider is asked first; the ledger rows are written only if it says
    yes. Every reversal carries its own unique reference, so a repeated call
    cannot refund twice.
    """
    from .payments import PaymentProviderError, get_provider

    payment = order.payments.filter(status=Payment.Status.PAID).order_by("-id").first()
    if payment is None:
        raise ValidationError({"order": "Nothing was paid on this order."})

    total = money(payment.amount if amount is None else amount)
    already = money(order.refunded_total)
    if already + total > money(order.total):
        raise ValidationError({"amount": "That is more than the order is worth."})

    reference = f"order:{order.id}:refund:{payment.id}"
    if Transaction.objects.filter(reference=reference).exists():
        raise ValidationError({"order": "This order was already refunded."})

    provider = get_provider(payment.provider or None)
    try:
        result = provider.refund(payment, total)
    except PaymentProviderError as exc:
        raise ValidationError({"provider": str(exc)})
    if not result.ok:
        raise ValidationError({"provider": result.message or "The gateway refused the refund."})

    with db_transaction.atomic():
        platform = platform_wallet()
        # the split is clawed back first: the stores and the rider give their
        # share back to the platform, then the platform returns the whole total
        for sub in order.sub_orders.exclude(status__in=VOID):
            store_wallet = wallet_for(sub.store.owner)
            amount_back = money(sub.goods_total)
            if amount_back <= ZERO:
                continue
            store_wallet.debit(
                amount_back,
                Transaction.Kind.STORE_EARNING,
                order=order,
                note=f"Store earning reversed for order #{order.id}",
                reference=f"suborder:{sub.id}:store_earning:refund",
            )
            platform.credit(
                amount_back,
                Transaction.Kind.STORE_EARNING,
                order=order,
                note=f"Store share clawed back for order #{order.id}",
                reference=f"suborder:{sub.id}:store_earning:refund:platform",
            )

        delivery = getattr(order, "delivery", None)
        if delivery is not None and delivery.driver_id:
            rider_wallet = wallet_for(delivery.driver)
            rider_share = money(delivery.fee)
            if rider_share > ZERO:
                rider_wallet.debit(
                    rider_share,
                    Transaction.Kind.RIDER_EARNING,
                    order=order,
                    note=f"Rider earning reversed for order #{order.id}",
                    reference=f"order:{order.id}:rider_earning:refund",
                )
                platform.credit(
                    rider_share,
                    Transaction.Kind.RIDER_EARNING,
                    order=order,
                    note=f"Rider share clawed back for order #{order.id}",
                    reference=f"order:{order.id}:rider_earning:refund:platform",
                )

        platform.debit(
            total,
            Transaction.Kind.REFUND,
            order=order,
            note=f"Refund for order #{order.id}",
            reference=reference,
        )

        order.refunded_total = already + total
        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=["status"])
        order.save(update_fields=["refunded_total", "updated_at"])
        refresh_order_status(order)

    order.refresh_from_db()
    return {
        "order": order.id,
        "amount": money_str(total),
        "provider": provider.name,
        "provider_reference": result.reference,
        "message": result.message,
        "refunded_total": money_str(order.refunded_total),
    }
