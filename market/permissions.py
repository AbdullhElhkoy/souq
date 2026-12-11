"""Who may do what, and which rows each role is allowed to see.

Views ask these helpers for a queryset instead of filtering by hand, so a new
endpoint cannot quietly forget a scope: if a row is not in the queryset, the
view returns 404 and never reveals that it exists.
"""

from rest_framework.permissions import BasePermission

from .models import Delivery, Order, Product, Store, SubOrder, User, VerificationStatus


# ---------------------------------------------------------------------------
# Role tests
# ---------------------------------------------------------------------------


def is_admin(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and (user.is_staff or user.role == User.Role.ADMIN)
    )


def is_seller(user) -> bool:
    return bool(user and user.is_authenticated and user.role == User.Role.SELLER)


def is_driver(user) -> bool:
    return bool(user and user.is_authenticated and user.role == User.Role.DRIVER)


def is_buyer(user) -> bool:
    return bool(user and user.is_authenticated and user.role == User.Role.BUYER)


# ---------------------------------------------------------------------------
# Permission classes
# ---------------------------------------------------------------------------


class IsAdmin(BasePermission):
    message = "Only the platform team can do that."

    def has_permission(self, request, view):
        return is_admin(request.user)


class IsSellerOrAdmin(BasePermission):
    message = "Only a seller can do that."

    def has_permission(self, request, view):
        return is_seller(request.user) or is_admin(request.user)


class IsBuyerOrAdmin(BasePermission):
    message = "Only a buyer can do that."

    def has_permission(self, request, view):
        return is_buyer(request.user) or is_admin(request.user)


class IsDriverOrAdmin(BasePermission):
    message = "Only a rider can do that."

    def has_permission(self, request, view):
        return is_driver(request.user) or is_admin(request.user)


class IsStoreOwnerOrAdmin(BasePermission):
    """Object level: the store on this object belongs to the caller."""

    message = "That is not your store."

    def has_object_permission(self, request, view, obj):
        owner_id = getattr(obj, "owner_id", None)
        if owner_id is None and hasattr(obj, "store"):
            owner_id = obj.store.owner_id
        return is_admin(request.user) or owner_id == request.user.id


# ---------------------------------------------------------------------------
# Scoped querysets
# ---------------------------------------------------------------------------


def visible_stores(user):
    """Public browsing only ever shows active, verified stores.

    A store still under review is invisible to buyers, so nobody can order from
    it even before the write paths refuse. Its owner still sees it.
    """
    qs = Store.objects.select_related("owner", "city")
    if is_admin(user):
        return qs
    if is_seller(user):
        return qs.filter(owner=user)
    return qs.filter(is_active=True, verification_status=VerificationStatus.VERIFIED)


def visible_products(user):
    qs = Product.objects.select_related("store", "store__city")
    if is_admin(user):
        return qs
    if is_seller(user):
        return qs.filter(store__owner=user)
    return qs.filter(
        is_available=True,
        store__is_active=True,
        store__verification_status=VerificationStatus.VERIFIED,
    )


def visible_orders(user):
    qs = Order.objects.select_related("buyer", "city")
    if is_admin(user):
        return qs
    if is_seller(user):
        return qs.filter(sub_orders__store__owner=user).distinct()
    if is_driver(user):
        return qs.filter(delivery__driver=user).distinct()
    if is_buyer(user):
        return qs.filter(buyer=user)
    return qs.none()


def visible_sub_orders(user):
    qs = SubOrder.objects.select_related("store", "order")
    if is_admin(user):
        return qs
    if is_seller(user):
        return qs.filter(store__owner=user)
    if is_driver(user):
        return qs.filter(order__delivery__driver=user)
    if is_buyer(user):
        return qs.filter(order__buyer=user)
    return qs.none()


def visible_deliveries(user):
    qs = Delivery.objects.select_related("order", "driver")
    if is_admin(user):
        return qs
    if is_driver(user):
        return qs.filter(driver=user)
    if is_buyer(user):
        return qs.filter(order__buyer=user)
    if is_seller(user):
        return qs.filter(order__sub_orders__store__owner=user).distinct()
    return qs.none()


# ---------------------------------------------------------------------------
# Order participation, used by split / rate / pay
# ---------------------------------------------------------------------------


def order_participant_ids(order) -> set:
    """Everyone with a stake in an order: buyer, its stores' owners, its rider."""
    ids = {order.buyer_id}
    ids.update(order.sub_orders.values_list("store__owner_id", flat=True))
    delivery = getattr(order, "delivery", None)
    if delivery is not None and delivery.driver_id:
        ids.add(delivery.driver_id)
    return {i for i in ids if i}


def can_view_order(user, order) -> bool:
    return is_admin(user) or user.id in order_participant_ids(order)


def can_pay_order(user, order) -> bool:
    return is_admin(user) or order.buyer_id == user.id


def can_manage_store_order(user, order) -> bool:
    """A seller may act on an order only through their own sub-order."""
    if is_admin(user):
        return True
    return order.sub_orders.filter(store__owner=user).exists()
