"""Business rules: pricing, the order state machine, and the money ledger.

Every mutation the API needs lives here so the views stay thin and the rules
stay testable in one place.
"""

from decimal import Decimal
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone

from .models import (
    ZERO,
    Delivery,
    Order,
    OrderItem,
    Payment,
    Product,
    Settlement,
    SubOrder,
    Transaction,
    User,
    Wallet,
    money,
)

VOID = SubOrder.VOID_STATUSES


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
    """One rider per order. Every live slice must be ready first."""
    if driver.role != User.Role.DRIVER:
        raise ValidationError({"driver": "That user is not a driver."})
    if order.status in (Order.Status.DELIVERED, Order.Status.CLOSED_AFTER_RATING, Order.Status.CANCELLED):
        raise ValidationError({"order": f"Order is '{order.status}'."})

    active = [s for s in order.sub_orders.all() if s.status not in VOID]
    if not active:
        raise ValidationError({"order": "Nothing left to deliver on this order."})
    not_ready = [s for s in active if s.status != SubOrder.Status.READY]
    if not_ready:
        names = ", ".join(s.store.name for s in not_ready)
        raise ValidationError({"order": f"Still waiting on: {names}."})

    now = timezone.now()
    with db_transaction.atomic():
        delivery, _ = Delivery.objects.get_or_create(
            order=order, defaults={"fee": money(order.delivery_fee)}
        )
        delivery.driver = driver
        delivery.status = Delivery.Status.ASSIGNED
        delivery.assigned_at = now
        delivery.save()

        for sub in active:
            set_sub_order_status(sub, SubOrder.Status.WITH_DRIVER)
        order.status = Order.Status.WITH_DRIVER
        order.save(update_fields=["status", "updated_at"])
    return delivery


def mark_delivery_picked_up(delivery: Delivery):
    """Rider collected from the store(s).

    The slices already moved to `with_driver` when the order was assigned; this
    records the pickup itself, and moves any slice that was still waiting at the
    store so the buyer sees the truth.
    """
    if delivery.driver_id is None:
        raise ValidationError({"delivery": "Assign a driver before picking up."})
    if delivery.status not in (Delivery.Status.PENDING, Delivery.Status.ASSIGNED):
        raise ValidationError({"delivery": f"Delivery is '{delivery.status}'."})

    with db_transaction.atomic():
        delivery.status = Delivery.Status.PICKED_UP
        delivery.picked_up_at = timezone.now()
        delivery.save(update_fields=["status", "picked_up_at", "updated_at"])

        for sub in delivery.order.sub_orders.all():
            if sub.status == SubOrder.Status.READY:
                set_sub_order_status(sub, SubOrder.Status.WITH_DRIVER)
    return delivery


def mark_delivery_delivered(delivery: Delivery):
    """Rider dropped the order off: stores get paid, the rider gets paid."""
    if delivery.status not in (Delivery.Status.ASSIGNED, Delivery.Status.PICKED_UP):
        raise ValidationError({"delivery": f"Delivery is '{delivery.status}'."})

    order = delivery.order
    with db_transaction.atomic():
        delivery.status = Delivery.Status.DELIVERED
        delivery.delivered_at = timezone.now()
        delivery.save()

        for sub in order.sub_orders.all():
            if sub.status == SubOrder.Status.WITH_DRIVER:
                set_sub_order_status(sub, SubOrder.Status.DELIVERED)

        order.delivered_at = timezone.now()
        order.save(update_fields=["delivered_at", "updated_at"])
        release_rider_earning(delivery)
        refresh_order_status(order)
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
