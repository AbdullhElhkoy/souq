"""DRF serializers for the scaffold API."""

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


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = City
        fields = ["id", "name", "name_ar", "slug", "latitude", "longitude", "is_active"]
        read_only_fields = ["id"]


class StoreSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source="owner.full_name", read_only=True)
    city_name = serializers.CharField(source="city.name", read_only=True)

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

    def validate_owner(self, owner):
        if owner.role != User.Role.SELLER:
            raise serializers.ValidationError(
                "Store owners need the 'seller' role. Update the user's role first."
            )
        return owner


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


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = ["id", "user", "label", "line1", "details", "city", "latitude", "longitude", "is_default"]
        read_only_fields = ["id"]


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "unit_price", "quantity", "line_total"]
        read_only_fields = fields


class SubOrderSerializer(serializers.ModelSerializer):
    store_name = serializers.CharField(source="store.name", read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)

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
    """Cart in, order out. Grouping by store and pricing happen in services."""

    buyer = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    city = serializers.PrimaryKeyRelatedField(queryset=City.objects.all())
    address = serializers.PrimaryKeyRelatedField(
        queryset=Address.objects.all(), required=False, allow_null=True
    )
    items = OrderLineSerializer(many=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    payment_method = serializers.ChoiceField(
        choices=Payment.Method.choices, required=False, default=Payment.Method.CASH
    )

    def create(self, validated_data):
        return services.create_order(
            buyer=validated_data["buyer"],
            city=validated_data["city"],
            lines=validated_data["items"],
            address=validated_data.get("address"),
            notes=validated_data.get("notes", ""),
            method=validated_data.get("payment_method", Payment.Method.CASH),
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
        read_only_fields = ["id"]

    def validate(self, attrs):
        order = attrs["order"]
        if attrs["rater"].id not in (order.buyer_id,):
            # stores and riders rate buyers too; keep the door open but be explicit
            pass
        if attrs["rater"].id == attrs["ratee"].id:
            raise serializers.ValidationError("You cannot rate yourself.")
        return attrs
