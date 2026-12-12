"""The سوق API.

Every endpoint needs a logged-in user except the catalogue reads and the two
OTP endpoints. Rules live in market/services.py; who-may-see-what lives in
market/permissions.py, and each view asks it for a scoped queryset so a row the
caller may not see comes back as 404 rather than as a hint that it exists.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError as ApiValidationError
from rest_framework.permissions import SAFE_METHODS, AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from . import services
from .models import (
    ZERO,
    City,
    Delivery,
    DeliveryOffer,
    DriverProfile,
    Order,
    Policy,
    PolicyAcceptance,
    Product,
    Rating,
    Report,
    Store,
    VerificationCheck,
    VerificationDocument,
    SubOrder,
    User,
)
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
    AvailabilitySerializer,
    CitySerializer,
    DeliveryHandoverSerializer,
    DeliveryOfferSerializer,
    DeliverySerializer,
    DriverProfileSerializer,
    OrderCreateSerializer,
    OrderSerializer,
    PaySerializer,
    PickupSerializer,
    PolicyAcceptanceSerializer,
    PolicySerializer,
    PolicySummarySerializer,
    ProductSerializer,
    RankedRiderSerializer,
    RatingSerializer,
    ReassignSerializer,
    RejectSerializer,
    ReportActionSerializer,
    ReportCreateSerializer,
    ReportSerializer,
    RiderDeliverySerializer,
    RiderOfferSerializer,
    RiderProfileSerializer,
    RiderProfileUpdateSerializer,
    StoreSerializer,
    SubOrderAdvanceSerializer,
    SubOrderSerializer,
    VerificationCheckCreateSerializer,
    VerificationDocumentSerializer,
    VerificationDocumentUploadSerializer,
    VerificationCheckSerializer,
    VerificationDecisionSerializer,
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
                "payment_methods": reverse("payment-methods", request=request),
                "policies": reverse("policy-list", request=request),
                "reports": reverse("report-list", request=request),
                "my_verification": reverse("my-verification", request=request),
                "rider_offers": reverse("rider-offers", request=request),
                "admin_deliveries": reverse("admin-deliveries", request=request),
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
        return Response(
            OrderSerializer(
                order, context={"request": request, "include_rider": True}
            ).data
        )


class OrderPayView(APIView):
    """The buyer pays their own order."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        if not can_pay_order(request.user, order):
            raise PermissionDenied("Only the buyer pays for this order.")
        # With a real gateway running, money only moves through a signed
        # callback. This endpoint stays for the fake and manual providers, and
        # for an admin marking a pilot order paid by hand.
        from django.conf import settings as django_settings

        provider = (getattr(django_settings, "PAYMENT_PROVIDER", "fake") or "fake").lower()
        if provider not in ("fake", "manual") and not is_admin(request.user):
            raise PermissionDenied(
                "الدفع بيتم من بوابة الدفع. استخدم /api/orders/<id>/pay/intent/."
            )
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


class OrderRiderCandidatesView(APIView):
    """GET /api/orders/<id>/riders/ - who could take this order, best first.

    Platform only: the ranked list the dispatch runs on, with each rider's
    rating, photo, vehicle and how many live trips they already hold, plus the
    offer that is open right now (if any).
    """

    permission_classes = [IsAdmin]

    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        delivery = getattr(order, "delivery", None)
        live = services.live_offer_for(delivery) if delivery else None
        return Response(
            {
                "order_id": order.id,
                "order_status": order.status,
                "delivery": DeliverySerializer(delivery).data if delivery else None,
                "live_offer": DeliveryOfferSerializer(live).data if live else None,
                "candidates": RankedRiderSerializer(
                    services.ranked_riders(order), many=True
                ).data,
                "offers": (
                    DeliveryOfferSerializer(
                        delivery.offers.select_related("driver").all()[:20], many=True
                    ).data
                    if delivery
                    else []
                ),
            }
        )


class OrderDispatchView(APIView):
    """POST /api/orders/<id>/dispatch/ - open the trip and ask the best rider."""

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        delivery = run(services.start_dispatch, order, request.user)
        order.refresh_from_db()
        live = services.live_offer_for(delivery)
        return Response(
            {
                "order": OrderSerializer(order, context={"request": request}).data,
                "delivery": DeliverySerializer(delivery).data,
                "offer": DeliveryOfferSerializer(live).data if live else None,
                "needs_attention": delivery.needs_attention,
                "attention_reason": delivery.attention_reason,
            }
        )


class AdminUnassignedDeliveriesView(APIView):
    """GET /api/admin/deliveries/ - trips nobody is running yet, worst first."""

    permission_classes = [IsAdmin]

    def get(self, request):
        qs = (
            Delivery.objects.filter(
                driver__isnull=True,
                status=Delivery.Status.PENDING,
                order__status__in=[
                    Order.Status.PAID,
                    Order.Status.ACCEPTED,
                    Order.Status.READY,
                ],
            )
            .select_related("order", "order__city")
            .order_by("-needs_attention", "order__created_at")
        )
        rows = []
        for delivery in qs[:50]:
            live = services.live_offer_for(delivery)
            rows.append(
                {
                    "delivery": DeliverySerializer(delivery).data,
                    "order_id": delivery.order_id,
                    "city": delivery.order.city.name if delivery.order.city_id else "",
                    "offer_round": delivery.offer_round,
                    "next_offer_at": delivery.next_offer_at,
                    "needs_attention": delivery.needs_attention,
                    "attention_reason": delivery.attention_reason,
                    "live_offer": DeliveryOfferSerializer(live).data if live else None,
                    "candidates": len(services.ranked_riders(delivery.order)),
                }
            )
        return Response({"count": qs.count(), "deliveries": rows})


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
                    "verification": services.verification_payload(request.user),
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
                "verification": services.verification_payload(request.user),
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
                "verification": services.verification_payload(request.user),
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
    """POST /api/deliveries/<id>/pickup/ - the rider has it from the store.

    With `{"sub_order": <id>}` it collects that one store's slice; with no body
    it collects everything that is ready. Each slice moves to `with_driver` on
    its own, so the order only reaches `with_driver` once every slice is on the
    bike.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        delivery = get_object_or_404(visible_deliveries(request.user), pk=pk)
        if not is_admin(request.user) and delivery.driver_id != request.user.id:
            raise PermissionDenied("That delivery is not assigned to you.")
        serializer = PickupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sub_order = None
        sub_order_id = serializer.validated_data.get("sub_order")
        if sub_order_id:
            sub_order = get_object_or_404(SubOrder, pk=sub_order_id)
        delivery = run(services.mark_delivery_picked_up, delivery, sub_order)
        delivery.refresh_from_db()
        return Response(
            {
                "delivery": RiderDeliverySerializer(delivery).data,
                "order": OrderSerializer(
                    delivery.order, context={"request": request}
                ).data,
            }
        )


class DeliveryReassignView(APIView):
    """POST /api/deliveries/<id>/reassign/ - the platform moves a live trip.

    Works before and after pickup. The fee follows the trip: whoever delivers
    it is the one paid, and the handover is on the record for both riders.
    """

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        delivery = get_object_or_404(Delivery.objects.select_related("order"), pk=pk)
        serializer = ReassignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delivery = run(
            services.reassign_delivery,
            delivery,
            serializer.validated_data["driver"],
            request.user,
            serializer.validated_data.get("reason", ""),
        )
        delivery.refresh_from_db()
        return Response(
            {
                "delivery": DeliverySerializer(delivery).data,
                "order": OrderSerializer(
                    delivery.order, context={"request": request}
                ).data,
                "handovers": DeliveryHandoverSerializer(
                    delivery.handovers.select_related("from_driver", "to_driver", "by"),
                    many=True,
                ).data,
            }
        )


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


class MyVerificationView(APIView):
    """GET /api/verification/ - my own review state, and what I still owe.

    A seller sees their store's status and the reason it was rejected; a rider
    sees their profile's. Both get the list of policies they still have to
    accept before the platform can verify them.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        payload = services.verification_payload(request.user)
        audience = (
            request.user.role
            if request.user.role in (User.Role.SELLER, User.Role.DRIVER)
            else None
        )
        required = []
        if audience:
            accepted = services.accepted_policies(request.user)
            required = [
                {"slug": policy.slug, "title_ar": policy.title_ar, "accepted": policy.slug in accepted}
                for policy in Policy.objects.filter(is_active=True, audience=audience)
            ]
        payload["policies"] = required
        return Response(payload)


class AdminStoreVerificationView(APIView):
    """POST /api/admin/stores/<id>/verification/  {"status": ..., "reason": ...}"""

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        store = get_object_or_404(Store, pk=pk)
        serializer = VerificationDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(
            services.set_store_verification,
            store,
            serializer.validated_data["status"],
            serializer.validated_data.get("reason", ""),
            request.user,
        )
        store.refresh_from_db()
        return Response(StoreSerializer(store, context={"request": request}).data)


class AdminDriverListView(APIView):
    """GET /api/admin/drivers/?status=<pending|verified|rejected> - the review queue."""

    permission_classes = [IsAdmin]

    def get(self, request):
        profiles = DriverProfile.objects.select_related("user").order_by("-created_at")
        status_filter = request.query_params.get("status")
        if status_filter:
            profiles = profiles.filter(verification_status=status_filter)
        return Response(DriverProfileSerializer(profiles[:200], many=True).data)


class AdminDriverVerificationView(APIView):
    """POST /api/admin/drivers/<user id>/verification/  {"status": ..., "reason": ...}"""

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk, role=User.Role.DRIVER)
        serializer = VerificationDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(
            services.set_driver_verification,
            user,
            serializer.validated_data["status"],
            serializer.validated_data.get("reason", ""),
            request.user,
        )
        profile = services.driver_profile_for(user, create=False)
        return Response(DriverProfileSerializer(profile).data)


# ---------------------------------------------------------------------------
# Policies
# ---------------------------------------------------------------------------


class PolicyListView(APIView):
    """Public: the pages the app can show."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        policies = Policy.objects.filter(is_active=True)
        audience = request.query_params.get("audience")
        if audience:
            policies = policies.filter(audience__in=[audience, Policy.Audience.ALL])
        return Response(PolicySummarySerializer(policies, many=True).data)


class MyPoliciesView(APIView):
    """GET /api/policies/mine/ - what I have accepted, and when."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        acceptances = PolicyAcceptance.objects.filter(user=request.user).select_related("policy")
        accepted = {a.policy.slug: a for a in acceptances}
        rows = []
        for policy in Policy.objects.filter(is_active=True):
            acceptance = accepted.get(policy.slug)
            rows.append(
                {
                    "slug": policy.slug,
                    "title_ar": policy.title_ar,
                    "audience": policy.audience,
                    "version": policy.version,
                    "requires_acceptance": policy.requires_acceptance,
                    "accepted": acceptance is not None,
                    "accepted_at": acceptance.accepted_at if acceptance else None,
                }
            )
        return Response(rows)


class PolicyDetailView(APIView):
    """Public: one policy with its full text."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, slug):
        policy = get_object_or_404(Policy.objects.filter(is_active=True), slug=slug)
        return Response(PolicySerializer(policy).data)


class PolicyAcceptView(APIView):
    """POST /api/policies/<slug>/accept/ - I agree, and here is who and when."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        policy = get_object_or_404(Policy.objects.filter(is_active=True), slug=slug)
        ip = request.META.get("REMOTE_ADDR") or None
        acceptance = services.accept_policy(request.user, policy, ip_address=ip)
        return Response(PolicyAcceptanceSerializer(acceptance).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


class ReportListCreateView(APIView):
    """POST /api/reports/ - flag a store or a product.

    GET returns the caller's own reports; an admin gets the queue, newest first,
    filtered with ?state=open|actioned|dismissed.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        reports = Report.objects.select_related("store", "product", "reporter", "handled_by")
        if is_admin(request.user):
            state_filter = request.query_params.get("state")
            if state_filter:
                reports = reports.filter(state=state_filter)
        else:
            reports = reports.filter(reporter=request.user)
        return Response(ReportSerializer(reports[:200], many=True).data)

    def post(self, request):
        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = serializer.save(reporter=request.user)
        return Response(ReportSerializer(report).data, status=status.HTTP_201_CREATED)


class AdminReportActionView(APIView):
    """POST /api/admin/reports/<id>/action/  {"action": ..., "note": ...}

    Actioning unpublishes the product or suspends the store; dismissing leaves
    it alone. Either way the row keeps who decided and why.
    """

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        report = get_object_or_404(Report, pk=pk)
        serializer = ReportActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(
            services.resolve_report,
            report,
            serializer.validated_data["action"],
            request.user,
            serializer.validated_data.get("note", ""),
        )
        report.refresh_from_db()
        return Response(ReportSerializer(report).data)


class AdminVerificationCheckView(APIView):
    """GET /api/admin/checks/?store=<id>|?driver=<id>  |  POST /api/admin/checks/

    Records what was checked: the kind, the reference the admin wrote down, the
    date, and when it expires. The certificate itself is never stored.
    """

    permission_classes = [IsAdmin]

    def get(self, request):
        checks = VerificationCheck.objects.select_related("store", "driver").order_by(
            "-checked_at", "-id"
        )
        store = request.query_params.get("store")
        driver = request.query_params.get("driver")
        if store and store.isdigit():
            checks = checks.filter(store_id=store)
        if driver and driver.isdigit():
            checks = checks.filter(driver_id=driver)
        return Response(VerificationCheckSerializer(checks[:200], many=True).data)

    def post(self, request):
        serializer = VerificationCheckCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        check = run(
            services.record_verification_check,
            data["kind"],
            data["reference"],
            store=data.get("store"),
            driver=data.get("driver"),
            checked_at=data.get("checked_at"),
            expires_at=data.get("expires_at"),
            by=request.user,
            note=data.get("note", ""),
        )
        return Response(VerificationCheckSerializer(check).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Verification documents (private files)
# ---------------------------------------------------------------------------


class MyDocumentView(APIView):
    """GET /api/verification/document/  |  POST the same path (multipart).

    One current document per account: a new upload replaces the old one and the
    old bytes are deleted at that moment. The response is metadata only.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        document = services.document_for(request.user)
        if document is None:
            return Response({"document": None})
        return Response({"document": VerificationDocumentSerializer(document).data})

    def post(self, request):
        serializer = VerificationDocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        document = run(
            services.save_verification_document,
            request.user,
            serializer.validated_data["file"],
            serializer.validated_data["kind"],
        )
        return Response(
            {"document": VerificationDocumentSerializer(document).data},
            status=status.HTTP_201_CREATED,
        )


class AdminDocumentListView(APIView):
    """GET /api/admin/documents/?review=&user= - what is waiting for a look."""

    permission_classes = [IsAdmin]

    def get(self, request):
        documents = VerificationDocument.objects.select_related("user", "reviewed_by")
        review = request.query_params.get("review")
        if review:
            documents = documents.filter(review=review)
        user = request.query_params.get("user")
        if user and user.isdigit():
            documents = documents.filter(user_id=user)
        return Response(VerificationDocumentSerializer(documents[:200], many=True).data)


class AdminDocumentDownloadView(APIView):
    """GET /api/admin/documents/<id>/file/ - staff only, streamed, never linked.

    This is the only way to read a document. There is no static route, no public
    URL, and the storage itself refuses to build one.
    """

    permission_classes = [IsAdmin]

    def get(self, request, pk):
        document = get_object_or_404(VerificationDocument, pk=pk)
        if not document.file:
            raise Http404("This document is no longer on file.")
        filename = document.original_name or f"document-{document.pk}"
        response = FileResponse(
            document.file.open("rb"),
            as_attachment=True,
            filename=filename,
            content_type=document.content_type or "application/octet-stream",
        )
        response["Cache-Control"] = "no-store"
        return response


# ---------------------------------------------------------------------------
# The rider's own profile, and the card the buyer and seller see
# ---------------------------------------------------------------------------


class RiderProfileView(APIView):
    """GET /api/rider/profile/  |  PATCH it (multipart for the photo).

    A rider fills their own name, vehicle, plate and photo. Until they do, the
    platform cannot verify them, and `missing` says what is left.
    """

    permission_classes = [IsDriverOrAdmin]

    def get(self, request):
        profile = services.driver_profile_for(request.user)
        if profile is None:
            raise PermissionDenied("Only a rider has a rider profile.")
        return Response(RiderProfileSerializer(profile).data)

    def patch(self, request):
        if request.user.role != User.Role.DRIVER and not is_admin(request.user):
            raise PermissionDenied("Only a rider edits a rider profile.")
        serializer = RiderProfileUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        profile = run(
            services.save_driver_profile,
            request.user,
            serializer.validated_data,
            serializer.validated_data.get("photo"),
        )
        return Response(RiderProfileSerializer(profile).data)


class RiderOffersView(APIView):
    """GET /api/rider/offers/ - the trips I am being asked to take right now.

    `offers` is what is open this minute, soonest to run out first; `answered`
    is what I already said yes or no to, newest first.
    """

    permission_classes = [IsDriverOrAdmin]

    def get(self, request):
        profile = services.driver_profile_for(request.user, create=False)
        mine = (
            DeliveryOffer.objects.filter(driver=request.user)
            .select_related("delivery", "delivery__order", "delivery__order__address")
            .prefetch_related(
                "delivery__order__sub_orders__store",
                "delivery__order__sub_orders__items",
            )
        )
        live = mine.filter(
            status=DeliveryOffer.Status.OFFERED, expires_at__gt=timezone.now()
        ).order_by("expires_at")
        answered = mine.exclude(status=DeliveryOffer.Status.OFFERED).order_by(
            "-created_at"
        )[:10]
        return Response(
            {
                "is_available": bool(profile.is_available) if profile else False,
                "verification": services.verification_payload(request.user),
                "offers": RiderOfferSerializer(live, many=True).data,
                "answered": RiderOfferSerializer(answered, many=True).data,
            }
        )


class RiderAvailabilityView(APIView):
    """POST /api/rider/availability/ - the rider's own switch on new offers.

    Off only stops new offers: a trip already on their bike carries on.
    """

    permission_classes = [IsDriverOrAdmin]

    def post(self, request):
        serializer = AvailabilitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = services.driver_profile_for(request.user, create=False)
        if profile is None:
            raise PermissionDenied("Only a rider has a rider profile.")
        profile.is_available = serializer.validated_data["is_available"]
        profile.save(update_fields=["is_available", "updated_at"])
        return Response(RiderProfileSerializer(profile).data)


class RiderOfferRespondView(APIView):
    """POST /api/rider/offers/<id>/accept/  |  /decline/ - answer an offer.

    Accepting makes the trip theirs. Declining moves it straight to the next
    rider, and the answer says whether somebody else was asked.
    """

    permission_classes = [IsDriverOrAdmin]

    def post(self, request, pk, action):
        offer = get_object_or_404(
            DeliveryOffer.objects.select_related("delivery", "delivery__order"), pk=pk
        )
        if offer.driver_id != request.user.id and not is_admin(request.user):
            raise Http404("No offer here.")
        rider = request.user if request.user.id == offer.driver_id else offer.driver

        if action == "accept":
            delivery = run(services.accept_offer, offer, rider)
            delivery.refresh_from_db()
            return Response(
                {
                    "accepted": True,
                    "delivery": RiderDeliverySerializer(delivery).data,
                    "order": OrderSerializer(
                        delivery.order, context={"request": request}
                    ).data,
                }
            )

        next_offer = run(
            services.decline_offer, offer, rider, request.data.get("reason", "")
        )
        return Response(
            {
                "declined": True,
                "next_offer_sent": next_offer is not None,
                "next_driver": next_offer.driver_id if next_offer else None,
            }
        )


class RiderPhotoView(APIView):
    """GET /api/riders/<user id>/photo/ - the rider's photo, to the right people.

    Only the rider themselves, the platform, or somebody on an order that rider
    is delivering. Nobody else, and never a public file path.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        user = get_object_or_404(User, pk=pk, role=User.Role.DRIVER)
        profile = services.driver_profile_for(user, create=False)
        if profile is None or not profile.photo:
            raise Http404("No photo here.")

        allowed = request.user.id == user.id or is_admin(request.user)
        if not allowed:
            orders = Order.objects.filter(delivery__driver=user)
            allowed = any(
                services.can_see_order(request.user, order) for order in orders[:50]
            )
        if not allowed:
            raise Http404("No photo here.")

        return FileResponse(
            profile.photo.open("rb"),
            content_type="image/jpeg",
            filename="rider.jpg",
        )


class OrderRiderView(APIView):
    """GET /api/orders/<id>/rider/ - the rider card for this one order.

    Participants only, and the phone number only while the order is live. This
    is the endpoint the seller's order screen and the buyer's order screen use.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        card = services.rider_card_for(request.user, order)
        if card is None:
            raise Http404("No rider on this order yet.")
        return Response(card)


# ---------------------------------------------------------------------------
# Payments: intent, callback, refund
# ---------------------------------------------------------------------------


class PaymentIntentView(APIView):
    """POST /api/orders/<id>/pay/intent/ - open an attempt with the gateway.

    The buyer gets a reference and, when the gateway has one, a checkout URL.
    Nothing is marked paid here: only a verified callback does that.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        if not can_pay_order(request.user, order):
            raise PermissionDenied("Only the buyer pays for this order.")
        payload = services.start_payment(
            order,
            method=request.data.get("method"),
            return_url=request.data.get("return_url", ""),
        )
        return Response(payload, status=status.HTTP_201_CREATED)


class PaymentWebhookView(APIView):
    """POST /api/payments/webhook/<provider>/ - the gateway calls us back.

    Public on purpose (the gateway has no login), protected by the signature
    check inside the provider, and idempotent through the event row.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, provider):
        headers = {key: value for key, value in request.headers.items()}
        headers.update(request.META)
        result = run(
            services.handle_payment_webhook, provider, request.body, headers
        )
        return Response(result)


class FakeCheckoutView(APIView):
    """POST /api/payments/fake/simulate/<order id>/  {"outcome": "success"}

    Development only: makes the fake gateway send its signed callback through
    the same webhook path a real gateway uses. Refused unless the active
    provider is the fake one.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from .payments import FakeProvider, get_provider

        provider = get_provider()
        if not isinstance(provider, FakeProvider):
            raise Http404("The fake gateway is not active.")
        order = get_object_or_404(visible_orders(request.user), pk=pk)
        outcome = request.data.get("outcome", "success")
        body, signature = provider.build_callback(
            order, outcome=outcome, event_id=request.data.get("event_id", "")
        )
        result = run(
            services.handle_payment_webhook,
            "fake",
            body,
            {"X-Souq-Signature": signature},
        )
        return Response(result)


class OrderRefundView(APIView):
    """POST /api/orders/<id>/refund/ - platform only: refund through the gateway.

    The gateway is asked first, then the ledger reverses the split.
    """

    permission_classes = [IsAdmin]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        result = run(
            services.refund_order,
            order,
            request.data.get("amount"),
            request.data.get("reason", ""),
            request.user,
        )
        return Response(result)
