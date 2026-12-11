"""The سوق API.

Every endpoint needs a logged-in user except the catalogue reads and the two
OTP endpoints. Rules live in market/services.py; who-may-see-what lives in
market/permissions.py, and each view asks it for a scoped queryset so a row the
caller may not see comes back as 404 rather than as a hint that it exists.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError as ApiValidationError
from rest_framework.permissions import SAFE_METHODS, AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from . import services
from .models import ZERO, City, Delivery, Order, Product, Rating, Store, SubOrder, User
from .permissions import (
    IsAdmin,
    IsBuyerOrAdmin,
    IsDriverOrAdmin,
    IsSellerOrAdmin,
    can_pay_order,
    can_view_order,
    is_admin,
    is_seller,
    visible_deliveries,
    visible_orders,
    visible_products,
    visible_stores,
    visible_sub_orders,
)
from .serializers import (
    AssignDriverSerializer,
    CitySerializer,
    DeliverySerializer,
    OrderCreateSerializer,
    OrderSerializer,
    PaySerializer,
    ProductSerializer,
    RatingSerializer,
    RejectSerializer,
    RiderDeliverySerializer,
    StoreSerializer,
    SubOrderAdvanceSerializer,
    SubOrderSerializer,
    money_str,
    split_payload,
)


def run(fn, *args, **kwargs):
    """Call a service and turn Django validation errors into 400s."""
    try:
        return fn(*args, **kwargs)
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise ApiValidationError(detail)


class ApiRootView(APIView):
    """Public index of the API."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(
            {
                "auth": {
                    "request_otp": reverse("auth-request-otp", request=request),
                    "verify_otp": reverse("auth-verify-otp", request=request),
                    "refresh": reverse("auth-refresh", request=request),
                    "me": reverse("auth-me", request=request),
                },
                "cities": reverse("city-list", request=request),
                "stores": reverse("store-list", request=request),
                "products": reverse("product-list", request=request),
                "orders": reverse("order-list", request=request),
                "sub_orders": reverse("sub-order-detail", args=[1], request=request),
                "docs": "See README.md for the auth flow and endpoint list.",
            }
        )


class PaymentMethodsView(APIView):
    """Public: what the app may offer at checkout.

    Online only unless cash is switched on for a pilot, so the app never shows
    a method the server would refuse.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(
            {
                "methods": services.allowed_payment_methods(),
                "default": services.default_payment_method(),
            }
        )


class CityListView(APIView):
    """Public: the cities the app serves."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        cities = City.objects.filter(is_active=True)
        return Response(CitySerializer(cities, many=True).data)


class StoreListCreateView(APIView):
    """GET /api/stores/?city=<id or slug>  |  POST /api/stores/ (seller)

    A buyer sees the active stores of a city. A seller sees their own stores,
    open or not. Only a seller creates a store, and it is always their own.
    """

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [AllowAny()]
        return [IsSellerOrAdmin()]

    def get(self, request):
        stores = visible_stores(request.user)
        city = request.query_params.get("city")
        if city:
            stores = (
                stores.filter(city__slug=city) if not city.isdigit() else stores.filter(city_id=city)
            )
        if request.query_params.get("mine") and is_seller(request.user):
            stores = stores.filter(owner=request.user)
        return Response(StoreSerializer(stores, many=True, context={"request": request}).data)

    def post(self, request):
        serializer = StoreSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        store = serializer.save()
        return Response(
            StoreSerializer(store, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class StoreDetailView(APIView):
    """GET one store; PATCH it if it is yours (name, open/closed, address...)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        store = get_object_or_404(visible_stores(request.user), pk=pk)
        return Response(StoreSerializer(store, context={"request": request}).data)

    def patch(self, request, pk):
        store = get_object_or_404(visible_stores(request.user), pk=pk)
        if not is_admin(request.user) and store.owner_id != request.user.id:
            raise PermissionDenied("That is not your store.")
        serializer = StoreSerializer(
            store, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ProductListView(APIView):
    """GET /api/products/?city=<id or slug>&store=<id>&q=<text>

    Public browsing: available products from active stores in a city. A seller
    browsing gets their own catalogue back, including items switched off.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        products = visible_products(request.user)
        city = request.query_params.get("city")
        if city:
            products = (
                products.filter(store__city__slug=city)
                if not city.isdigit()
                else products.filter(store__city_id=city)
            )
        store = request.query_params.get("store")
        if store and store.isdigit():
            products = products.filter(store_id=store)
        query = request.query_params.get("q")
        if query:
            products = products.filter(name__icontains=query)
        return Response(ProductSerializer(products, many=True).data)


class ProductCreateView(APIView):
    """POST /api/products/new/ (seller, into their own store)"""

    permission_classes = [IsSellerOrAdmin]

    def post(self, request):
        serializer = ProductSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        product = serializer.save()
        return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED)


class OrderListCreateView(APIView):
    """GET /api/orders/  |  POST /api/orders/ (buyer)

    Buyers see their own orders, sellers the orders containing their slices,
    riders the orders assigned to them, admins everything.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        orders = visible_orders(request.user)
        status_filter = request.query_params.get("status")
        if status_filter:
            orders = orders.filter(status=status_filter)
        return Response(
            OrderSerializer(orders[:100], many=True, context={"request": request}).data
        )

    def post(self, request):
        if not is_admin(request.user) and request.user.role != User.Role.BUYER:
            raise PermissionDenied("Only buyers can place orders.")

        buyer = request.user
        if is_admin(request.user) and request.data.get("buyer"):
            buyer = get_object_or_404(User, pk=request.data["buyer"])

        serializer = OrderCreateSerializer(
            data=request.data, context={"request": request, "buyer": buyer}
        )
        serializer.is_valid(raise_exception=True)
        order = run(serializer.save)
        return Response(
            OrderSerializer(order, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        return Response(OrderSerializer(order, context={"request": request}).data)


class OrderPayView(APIView):
    """The buyer pays their own order."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        if not can_pay_order(request.user, order):
            raise PermissionDenied("Only the buyer pays for this order.")
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(
            services.mark_order_paid,
            order,
            method=serializer.validated_data.get("method"),
            provider_reference=serializer.validated_data.get("provider_reference", ""),
        )
        order.refresh_from_db()
        return Response(OrderSerializer(order, context={"request": request}).data)


class OrderSplitView(APIView):
    """Who gets what. Buyer, the order's stores, its rider, admin."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        if not can_view_order(request.user, order):
            raise PermissionDenied("That order is not yours.")
        return Response(split_payload(order))


class OrderAssignDriverView(APIView):
    """Platform only: hand the order to a rider."""

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        serializer = AssignDriverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delivery = run(services.assign_driver, order, serializer.validated_data["driver"])
        order.refresh_from_db()
        return Response(
            {
                "order": OrderSerializer(order, context={"request": request}).data,
                "delivery": DeliverySerializer(delivery).data,
            }
        )


class OrderRateView(APIView):
    """Rate someone on the order, then close it (closed_after_rating)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        payload = request.data.copy()
        payload["order"] = order.id
        payload["rater"] = request.user.id
        serializer = RatingSerializer(data=payload, context={"request": request})
        serializer.is_valid(raise_exception=True)
        rating = serializer.save(rater=request.user)
        run(services.close_order_after_rating, order)
        order.refresh_from_db()
        return Response(
            {
                "rating": RatingSerializer(rating).data,
                "order": OrderSerializer(order, context={"request": request}).data,
            },
            status=status.HTTP_201_CREATED,
        )


class SubOrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        sub = get_object_or_404(visible_sub_orders(request.user), pk=pk)
        return Response(SubOrderSerializer(sub).data)


class SubOrderAdvanceView(APIView):
    """POST /api/sub-orders/<id>/advance/  {"status": "accepted"}

    A store moves its own slice to accepted then ready. Every later step
    belongs to the platform (driver assignment, delivery, closing).
    """

    permission_classes = [IsAuthenticated]
    STORE_STEPS = {SubOrder.Status.ACCEPTED, SubOrder.Status.READY}

    def post(self, request, pk):
        sub = get_object_or_404(visible_sub_orders(request.user), pk=pk)
        serializer = SubOrderAdvanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data.get("status")

        if not is_admin(request.user):
            if not is_seller(request.user) or sub.store.owner_id != request.user.id:
                raise PermissionDenied("That is not your store.")
            if target is None:
                target = services.next_sub_order_status(sub)
            if target not in self.STORE_STEPS:
                raise PermissionDenied(
                    "A store moves its own slice to accepted or ready. "
                    "Driver, delivery and closing steps belong to the platform."
                )

        run(services.advance_sub_order, sub, target)
        sub.refresh_from_db()
        return Response(
            {
                "sub_order": SubOrderSerializer(sub).data,
                "order": OrderSerializer(sub.order, context={"request": request}).data,
            }
        )


class SubOrderRejectView(APIView):
    """A store rejects its own slice; that part is refunded and the rest goes on."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        sub = get_object_or_404(visible_sub_orders(request.user), pk=pk)
        if not is_admin(request.user) and sub.store.owner_id != request.user.id:
            raise PermissionDenied("That is not your store.")
        serializer = RejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(services.reject_sub_order, sub, serializer.validated_data.get("reason", ""))
        sub.refresh_from_db()
        return Response(
            {
                "sub_order": SubOrderSerializer(sub).data,
                "order": OrderSerializer(sub.order, context={"request": request}).data,
            }
        )


class DeliveryDeliverView(APIView):
    """The assigned rider confirms drop-off: store and rider money is released."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        delivery = get_object_or_404(visible_deliveries(request.user), pk=pk)
        if not is_admin(request.user) and delivery.driver_id != request.user.id:
            raise PermissionDenied("That delivery is not assigned to you.")
        run(services.mark_delivery_delivered, delivery)
        delivery.refresh_from_db()
        return Response(
            {
                "delivery": DeliverySerializer(delivery).data,
                "order": OrderSerializer(delivery.order, context={"request": request}).data,
            }
        )


# ---------------------------------------------------------------------------
# Seller side
# ---------------------------------------------------------------------------


class SellerDashboardView(APIView):
    """GET /api/seller/dashboard/ - the seller's store and today's numbers.

    Everything here is derived from rows the seller already owns: their store,
    their sub-orders, their wallet. No new model.
    """

    permission_classes = [IsSellerOrAdmin]

    def get(self, request):
        store = Store.objects.filter(owner=request.user).select_related("city").first()
        today = timezone.localdate()

        if store is None:
            return Response(
                {
                    "store": None,
                    "wallet_balance": money_str(ZERO),
                    "today": {
                        "orders": 0,
                        "live": 0,
                        "awaiting_accept": 0,
                        "delivered": 0,
                        "revenue": money_str(ZERO),
                        "pending_revenue": money_str(ZERO),
                    },
                }
            )

        subs = SubOrder.objects.filter(store=store)
        live_statuses = [
            SubOrder.Status.NEW,
            SubOrder.Status.PAID,
            SubOrder.Status.ACCEPTED,
            SubOrder.Status.READY,
            SubOrder.Status.WITH_DRIVER,
        ]
        delivered_statuses = [
            SubOrder.Status.DELIVERED,
            SubOrder.Status.CLOSED_AFTER_RATING,
        ]
        delivered_today = subs.filter(
            delivered_at__date=today, status__in=delivered_statuses
        )
        live = subs.filter(status__in=live_statuses)

        revenue = delivered_today.aggregate(total=Sum("goods_total"))["total"] or ZERO
        pending = live.aggregate(total=Sum("goods_total"))["total"] or ZERO
        wallet = services.wallet_for(store.owner)

        return Response(
            {
                "store": StoreSerializer(store, context={"request": request}).data,
                "wallet_balance": money_str(wallet.balance),
                "today": {
                    "orders": subs.filter(created_at__date=today).count(),
                    "live": live.count(),
                    "awaiting_accept": subs.filter(status=SubOrder.Status.PAID).count(),
                    "delivered": delivered_today.count(),
                    "revenue": money_str(revenue),
                    "pending_revenue": money_str(pending),
                },
            }
        )


class SubOrderListView(APIView):
    """GET /api/sub-orders/?store=<id>&status=<state>

    The slices the caller may see: a seller's own, a buyer's order's, a rider's
    deliveries, everything for the platform.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        subs = visible_sub_orders(request.user)
        store = request.query_params.get("store")
        if store and store.isdigit():
            subs = subs.filter(store_id=store)
        status_filter = request.query_params.get("status")
        if status_filter:
            subs = subs.filter(status=status_filter)
        subs = subs.order_by("-created_at")[:100]
        return Response(SubOrderSerializer(subs, many=True).data)


class ProductDetailView(APIView):
    """GET or PATCH one product. Only its store's owner (or the platform)."""

    permission_classes = [IsSellerOrAdmin]

    def _product(self, request, pk):
        product = get_object_or_404(Product.objects.select_related("store"), pk=pk)
        if not is_admin(request.user) and product.store.owner_id != request.user.id:
            raise Http404("No product here.")
        return product

    def get(self, request, pk):
        return Response(ProductSerializer(self._product(request, pk)).data)

    def patch(self, request, pk):
        product = self._product(request, pk)
        serializer = ProductSerializer(
            product, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Rider side
# ---------------------------------------------------------------------------


class RiderDashboardView(APIView):
    """GET /api/rider/dashboard/ - live trips, today's earnings, wallet, history.

    Everything is filtered to the caller's own deliveries: a rider never sees
    another rider's trip, here or anywhere else.
    """

    permission_classes = [IsDriverOrAdmin]

    def get(self, request):
        today = timezone.localdate()
        mine = (
            Delivery.objects.filter(driver=request.user)
            .select_related("order", "order__address", "driver")
            .prefetch_related("order__sub_orders__store", "order__sub_orders__items")
        )
        live = mine.filter(
            status__in=[Delivery.Status.ASSIGNED, Delivery.Status.PICKED_UP]
        ).order_by("assigned_at")
        done = mine.filter(status=Delivery.Status.DELIVERED)
        done_today = done.filter(delivered_at__date=today)
        earnings = done_today.aggregate(total=Sum("fee"))["total"] or ZERO
        wallet = services.wallet_for(request.user)

        return Response(
            {
                "wallet_balance": money_str(wallet.balance),
                "today": {
                    "deliveries": done_today.count(),
                    "earnings": money_str(earnings),
                    "live": live.count(),
                },
                "live": RiderDeliverySerializer(live, many=True).data,
                "history": RiderDeliverySerializer(
                    done.order_by("-delivered_at")[:20], many=True
                ).data,
            }
        )


class DeliveryDetailView(APIView):
    """GET one delivery. Only the rider it belongs to (or the platform)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        delivery = get_object_or_404(visible_deliveries(request.user), pk=pk)
        return Response(RiderDeliverySerializer(delivery).data)


class DeliveryPickupView(APIView):
    """POST /api/deliveries/<id>/pickup/ - the rider has it from the store."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        delivery = get_object_or_404(visible_deliveries(request.user), pk=pk)
        if not is_admin(request.user) and delivery.driver_id != request.user.id:
            raise PermissionDenied("That delivery is not assigned to you.")
        run(services.mark_delivery_picked_up, delivery)
        delivery.refresh_from_db()
        return Response(
            {
                "delivery": RiderDeliverySerializer(delivery).data,
                "order": OrderSerializer(
                    delivery.order, context={"request": request}
                ).data,
            }
        )
