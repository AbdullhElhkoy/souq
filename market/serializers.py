"""DRF serializers for the API."""

from decimal import Decimal

from rest_framework import serializers

from . import services
from .models import (
    Address,
    City,
    Delivery,
    Order,
    OrderItem,
    Payment,
    Product,
    Rating,
    Store,
    SubOrder,
    User,
)
from .permissions import is_admin, order_participant_ids


def money_str(value) -> str:
    """Money leaves the API as a string, so no float ever touches a piaster."""
    return f"{Decimal(value):.2f}"


def split_payload(order) -> dict:
    """order_split() with every amount as a 2-place string."""
    split = services.order_split(order)
    return {
        "stores": [
            {
                "sub_order_id": item["sub_order_id"],
                "store_id": item["store_id"],
                "store_name": item["store_name"],
                "amount": money_str(item["amount"]),
            }
            for item in split["stores"]
        ],
        "store_total": money_str(split["store_total"]),
        "rider_total": money_str(split["rider_total"]),
        "platform_total": money_str(split["platform_total"]),
        "total": money_str(split["total"]),
    }


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


class UserSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "phone",
            "full_name",
            "email",
            "role",
            "role_display",
            "city",
            "is_staff",
            "date_joined",
        ]
        read_only_fields = fields


class RequestOTPSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)


class VerifyOTPSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    code = serializers.CharField(max_length=12)


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = ["id", "name", "name_ar", "slug", "latitude", "longitude", "is_active"]
        read_only_fields = ["id"]


class StoreSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source="owner.full_name", read_only=True)
    city_name = serializers.CharField(source="city.name", read_only=True)
    # optional: a seller's own store is filled in from the request
    owner = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Store
        fields = [
            "id",
            "owner",
            "owner_name",
            "city",
            "city_name",
            "name",
            "description",
            "address_text",
            "latitude",
            "longitude",
            "phone",
            "is_active",
            "is_open",
        ]
        read_only_fields = ["id"]
        # the (owner, name) uniqueness is checked in validate() below, because the
        # auto validator would demand `owner` in the payload and it comes from the request
        validators = []

    def validate(self, attrs):
        """A seller always creates their own store; only an admin may name another."""
        if self.instance is not None and "owner" not in attrs:
            # editing an existing store: ownership is already settled
            name = attrs.get("name", self.instance.name)
            clash = (
                Store.objects.filter(owner=self.instance.owner, name=name)
                .exclude(pk=self.instance.pk)
            )
            if clash.exists():
                raise serializers.ValidationError(
                    {"name": "You already have a store with that name."}
                )
            return attrs

        request = self.context.get("request")
        caller = getattr(request, "user", None)
        owner = attrs.get("owner")
        if owner is None:
            owner = caller
        if owner is None:
            raise serializers.ValidationError({"owner": "A store needs an owner."})
        if not is_admin(caller) and caller is not None and owner.id != caller.id:
            raise serializers.ValidationError({"owner": "You can only create your own store."})
        if owner.role != User.Role.SELLER:
            raise serializers.ValidationError(
                {"owner": "Store owners need the 'seller' role."}
            )
        name = attrs.get("name") or getattr(self.instance, "name", "")
        clash = Store.objects.filter(owner=owner, name=name)
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError({"name": "You already have a store with that name."})
        attrs["owner"] = owner
        return attrs


class ProductSerializer(serializers.ModelSerializer):
    store_name = serializers.CharField(source="store.name", read_only=True)
    city_id = serializers.IntegerField(source="store.city_id", read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "store",
            "store_name",
            "city_id",
            "name",
            "description",
            "price",
            "unit",
            "is_available",
        ]
        read_only_fields = ["id"]

    def validate_store(self, store):
        request = self.context.get("request")
        caller = getattr(request, "user", None)
        if caller is not None and not is_admin(caller) and store.owner_id != caller.id:
            raise serializers.ValidationError("That store is not yours.")
        return store


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = ["id", "user", "label", "line1", "details", "city", "latitude", "longitude", "is_default"]
        read_only_fields = ["id"]


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "unit_price", "quantity", "line_total"]
        read_only_fields = fields


class SubOrderSerializer(serializers.ModelSerializer):
    store_name = serializers.CharField(source="store.name", read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)
    order_notes = serializers.CharField(source="order.notes", read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)
    buyer_name = serializers.CharField(source="order.buyer.full_name", read_only=True)
    buyer_phone = serializers.CharField(source="order.buyer.phone", read_only=True)

    class Meta:
        model = SubOrder
        fields = [
            "id",
            "order",
            "store",
            "store_name",
            "status",
            "goods_total",
            "refunded_amount",
            "rejection_reason",
            "accept_deadline",
            "accepted_at",
            "ready_at",
            "delivered_at",
            "created_at",
            "order_notes",
            "order_status",
            "buyer_name",
            "buyer_phone",
            "items",
        ]
        read_only_fields = fields


class DeliverySerializer(serializers.ModelSerializer):
    driver_name = serializers.CharField(source="driver.full_name", read_only=True)

    class Meta:
        model = Delivery
        fields = [
            "id",
            "order",
            "driver",
            "driver_name",
            "status",
            "fee",
            "assigned_at",
            "delivered_at",
        ]
        read_only_fields = fields


class RiderDeliverySerializer(serializers.ModelSerializer):
    """What a rider needs to run one trip: where to collect, where to drop,
    how much is in it, and the fee they earn."""

    order_id = serializers.IntegerField(source="order.id", read_only=True)
    buyer_address = serializers.SerializerMethodField()
    items_count = serializers.SerializerMethodField()
    notes = serializers.CharField(source="order.notes", read_only=True)
    stores = serializers.SerializerMethodField()

    class Meta:
        model = Delivery
        fields = [
            "id",
            "order_id",
            "status",
            "fee",
            "assigned_at",
            "picked_up_at",
            "delivered_at",
            "buyer_address",
            "items_count",
            "notes",
            "stores",
        ]
        read_only_fields = fields

    def get_buyer_address(self, obj):
        if obj.order.address_text:
            return obj.order.address_text
        address = obj.order.address
        if address is None:
            return ""
        return f"{address.line1} {address.details}".strip()

    def get_items_count(self, obj):
        return sum(
            item.quantity
            for sub in obj.order.sub_orders.all()
            if sub.status not in SubOrder.VOID_STATUSES
            for item in sub.items.all()
        )

    def get_stores(self, obj):
        return [
            {
                "name": sub.store.name,
                "address": sub.store.address_text,
                "phone": sub.store.phone,
            }
            for sub in obj.order.sub_orders.all()
            if sub.status not in SubOrder.VOID_STATUSES
        ]


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "method", "status", "amount", "provider_reference", "note", "paid_at"]
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    buyer_name = serializers.CharField(source="buyer.full_name", read_only=True)
    sub_orders = SubOrderSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    delivery = serializers.SerializerMethodField()
    split = serializers.SerializerMethodField()
    net_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "buyer",
            "buyer_name",
            "city",
            "address",
            "address_text",
            "status",
            "goods_total",
            "platform_fee",
            "delivery_fee",
            "total",
            "refunded_total",
            "net_total",
            "notes",
            "created_at",
            "paid_at",
            "delivered_at",
            "closed_at",
            "sub_orders",
            "payments",
            "delivery",
            "split",
        ]
        read_only_fields = fields

    def get_delivery(self, obj):
        delivery = getattr(obj, "delivery", None)
        return DeliverySerializer(delivery).data if delivery else None

    def get_split(self, obj):
        return split_payload(obj)


class OrderLineSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    quantity = serializers.IntegerField(min_value=1)


class OrderCreateSerializer(serializers.Serializer):
    """Cart in, order out. The buyer is whoever is logged in."""

    city = serializers.PrimaryKeyRelatedField(queryset=City.objects.all())
    address = serializers.PrimaryKeyRelatedField(
        queryset=Address.objects.all(), required=False, allow_null=True
    )
    items = OrderLineSerializer(many=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    payment_method = serializers.ChoiceField(
        choices=Payment.Method.choices, required=False, allow_blank=True
    )

    def create(self, validated_data):
        return services.create_order(
            buyer=self.context["buyer"],
            city=validated_data["city"],
            lines=validated_data["items"],
            address=validated_data.get("address"),
            notes=validated_data.get("notes", ""),
            method=validated_data.get("payment_method") or None,
        )


class SubOrderAdvanceSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=SubOrder.Status.choices, required=False)


class RejectSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AssignDriverSerializer(serializers.Serializer):
    driver = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())


class PaySerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices, required=False)
    provider_reference = serializers.CharField(required=False, allow_blank=True, default="")


class RatingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Rating
        fields = ["id", "order", "rater", "ratee", "store", "driver", "score", "comment"]
        read_only_fields = ["id", "rater"]

    def validate(self, attrs):
        order = attrs["order"]
        ratee = attrs["ratee"]
        caller = self.context["request"].user
        if ratee.id == caller.id:
            raise serializers.ValidationError({"ratee": "You cannot rate yourself."})
        if not is_admin(caller) and caller.id not in order_participant_ids(order):
            raise serializers.ValidationError({"order": "That order is not yours."})
        if ratee.id not in order_participant_ids(order):
            raise serializers.ValidationError({"ratee": "That person is not part of this order."})
        return attrs
