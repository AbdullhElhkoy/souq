"""Minimal DRF API for the سوق scaffold.

Auth is deliberately open in this first pass (see README: phone OTP login is
the next piece). Every rule the API enforces comes from market/services.py.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import ValidationError as ApiValidationError
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView

from . import services
from .models import City, Delivery, Order, Product, Rating, Store, SubOrder, User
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
    StoreSerializer,
    split_payload,
    SubOrderAdvanceSerializer,
    SubOrderSerializer,
)


def run(fn, *args, **kwargs):
    """Call a service and turn Django validation errors into 400s."""
    try:
        return fn(*args, **kwargs)
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise ApiValidationError(detail)


class ApiRoot(APIView):
    def get(self, request):
        return Response(
            {
                "cities": reverse("city-list", request=request),
                "stores": reverse("store-list", request=request),
                "products": reverse("product-list", request=request),
                "orders": reverse("order-list", request=request),
                "sub_orders": reverse("sub-order-detail", args=[1], request=request),
                "docs": "See README.md for the endpoint list and curl examples.",
            }
        )


class CityListView(APIView):
    def get(self, request):
        cities = City.objects.filter(is_active=True)
        return Response(CitySerializer(cities, many=True).data)


class StoreListCreateView(APIView):
    """GET /api/stores/?city=<id or slug>  |  POST /api/stores/"""

    def get(self, request):
        stores = Store.objects.select_related("owner", "city").filter(is_active=True)
        city = request.query_params.get("city")
        if city:
            stores = stores.filter(city__slug=city) if not city.isdigit() else stores.filter(city_id=city)
        return Response(StoreSerializer(stores, many=True).data)

    def post(self, request):
        serializer = StoreSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        store = serializer.save()
        return Response(StoreSerializer(store).data, status=status.HTTP_201_CREATED)


class StoreDetailView(APIView):
    def get(self, request, pk):
        store = get_object_or_404(Store.objects.select_related("owner", "city"), pk=pk)
        return Response(StoreSerializer(store).data)


class ProductListView(APIView):
    """GET /api/products/?city=<id or slug>&store=<id>&q=<text>

    This is the "browse a city's market" call: every available product whose
    store sits in that city.
    """

    def get(self, request):
        products = Product.objects.select_related("store", "store__city").filter(
            is_available=True, store__is_active=True
        )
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
    def post(self, request):
        serializer = ProductSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        product = serializer.save()
        return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED)


class OrderListCreateView(APIView):
    """GET /api/orders/?buyer=<id>  |  POST /api/orders/"""

    def get(self, request):
        orders = Order.objects.select_related("buyer", "city")
        buyer = request.query_params.get("buyer")
        if buyer and buyer.isdigit():
            orders = orders.filter(buyer_id=buyer)
        status_filter = request.query_params.get("status")
        if status_filter:
            orders = orders.filter(status=status_filter)
        return Response(OrderSerializer(orders[:100], many=True).data)

    def post(self, request):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = run(serializer.save)
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)


class OrderDetailView(APIView):
    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        return Response(OrderSerializer(order).data)


class OrderPayView(APIView):
    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(
            services.mark_order_paid,
            order,
            method=serializer.validated_data.get("method"),
            provider_reference=serializer.validated_data.get("provider_reference", ""),
        )
        order.refresh_from_db()
        return Response(OrderSerializer(order).data)


class OrderSplitView(APIView):
    def get(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        return Response(split_payload(order))


class OrderAssignDriverView(APIView):
    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        serializer = AssignDriverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delivery = run(services.assign_driver, order, serializer.validated_data["driver"])
        order.refresh_from_db()
        return Response(
            {"order": OrderSerializer(order).data, "delivery": DeliverySerializer(delivery).data}
        )


class OrderRateView(APIView):
    """Rate the order, then close it (closed_after_rating)."""

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)
        payload = request.data.copy()
        payload.setdefault("order", order.id)
        serializer = RatingSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        rating = serializer.save()
        run(services.close_order_after_rating, order)
        order.refresh_from_db()
        return Response(
            {"rating": RatingSerializer(rating).data, "order": OrderSerializer(order).data},
            status=status.HTTP_201_CREATED,
        )


class SubOrderDetailView(APIView):
    def get(self, request, pk):
        sub = get_object_or_404(SubOrder, pk=pk)
        return Response(SubOrderSerializer(sub).data)


class SubOrderAdvanceView(APIView):
    """POST /api/sub-orders/<id>/advance/  {"status": "accepted"}  (status optional)"""

    def post(self, request, pk):
        sub = get_object_or_404(SubOrder, pk=pk)
        serializer = SubOrderAdvanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(services.advance_sub_order, sub, serializer.validated_data.get("status"))
        sub.refresh_from_db()
        return Response(
            {"sub_order": SubOrderSerializer(sub).data, "order": OrderSerializer(sub.order).data}
        )


class SubOrderRejectView(APIView):
    def post(self, request, pk):
        sub = get_object_or_404(SubOrder, pk=pk)
        serializer = RejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run(services.reject_sub_order, sub, serializer.validated_data.get("reason", ""))
        sub.refresh_from_db()
        return Response(
            {"sub_order": SubOrderSerializer(sub).data, "order": OrderSerializer(sub.order).data}
        )


class DeliveryDeliverView(APIView):
    """Rider confirms drop-off: store and rider money is released."""

    def post(self, request, pk):
        delivery = get_object_or_404(Delivery, pk=pk)
        run(services.mark_delivery_delivered, delivery)
        delivery.refresh_from_db()
        return Response(
            {"delivery": DeliverySerializer(delivery).data, "order": OrderSerializer(delivery.order).data}
        )
