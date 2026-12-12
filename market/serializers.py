"""DRF serializers for the API."""

from decimal import Decimal

from rest_framework import serializers

from . import services
from .models import (
    Address,
    City,
    Delivery,
    DeliveryHandover,
    DeliveryOffer,
    DriverProfile,
    Order,
    OrderItem,
    Payment,
    Policy,
    PolicyAcceptance,
    Product,
    Rating,
    Report,
    Store,
    SubOrder,
    User,
    VerificationCheck,
    VerificationDocument,
    VerificationStatus,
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
            "email",
            "commercial_register_no",
            "tax_card_no",
            "is_active",
            "is_open",
            "verification_status",
            "verification_reason",
            "verified_at",
        ]
        read_only_fields = ["id", "verification_status", "verification_reason", "verified_at"]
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
            "category",
            "is_available",
        ]
        read_only_fields = ["id"]

    def validate_store(self, store):
        request = self.context.get("request")
        caller = getattr(request, "user", None)
        if caller is not None and not is_admin(caller) and store.owner_id != caller.id:
            raise serializers.ValidationError("That store is not yours.")
        return store

    def validate(self, attrs):
        """A listing is checked for prohibited goods, and its store must be live."""
        from .prohibited import check_product

        instance = self.instance
        store = attrs.get("store") or getattr(instance, "store", None)
        request = self.context.get("request")
        caller = getattr(request, "user", None)

        publishing = instance is None or attrs.get("is_available", instance.is_available)
        if store is not None and publishing and not is_admin(caller):
            services.require_verified_store(store)

        name = attrs.get("name", getattr(instance, "name", ""))
        category = attrs.get("category", getattr(instance, "category", ""))
        description = attrs.get("description", getattr(instance, "description", ""))
        check_product(name, category, description)
        return attrs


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
                "sub_order_id": sub.id,
                "name": sub.store.name,
                "address": sub.store.address_text,
                "phone": sub.store.phone,
                "status": sub.status,
                "picked_up": bool(sub.picked_up_at),
                "picked_up_at": sub.picked_up_at,
            }
            for sub in obj.order.sub_orders.all()
            if sub.status not in SubOrder.VOID_STATUSES
        ]


class RankedRiderSerializer(serializers.Serializer):
    """One line of the rider ranking for an order: who, how good, how busy."""

    driver_id = serializers.IntegerField()
    name = serializers.CharField()
    phone = serializers.CharField()
    vehicle = serializers.CharField(allow_blank=True)
    vehicle_plate = serializers.CharField(allow_blank=True)
    photo_url = serializers.CharField(allow_null=True)
    rating = serializers.DecimalField(max_digits=4, decimal_places=2)
    rating_count = serializers.IntegerField()
    live_deliveries = serializers.IntegerField()
    deliveries_done = serializers.IntegerField()


class DeliveryOfferSerializer(serializers.ModelSerializer):
    """One offer, as the platform and the rider see it."""

    driver_name = serializers.CharField(source="driver.full_name", read_only=True)
    driver_phone = serializers.CharField(source="driver.phone", read_only=True)
    order_id = serializers.IntegerField(source="delivery.order_id", read_only=True)
    rating = serializers.DecimalField(
        source="rating_snapshot", max_digits=4, decimal_places=2, read_only=True
    )
    seconds_left = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryOffer
        fields = [
            "id",
            "delivery",
            "order_id",
            "driver",
            "driver_name",
            "driver_phone",
            "round",
            "rank",
            "rating",
            "live_deliveries_snapshot",
            "status",
            "expires_at",
            "responded_at",
            "note",
            "seconds_left",
        ]
        read_only_fields = fields

    def get_seconds_left(self, obj):
        if obj.status != DeliveryOffer.Status.OFFERED:
            return 0
        from django.utils import timezone

        left = (obj.expires_at - timezone.now()).total_seconds()
        return max(0, int(left))


class RiderOfferSerializer(serializers.ModelSerializer):
    """An offer as the rider's phone shows it: what the trip is and pays."""

    delivery_id = serializers.IntegerField(source="delivery.id", read_only=True)
    order_id = serializers.IntegerField(source="delivery.order_id", read_only=True)
    fee = serializers.SerializerMethodField()
    buyer_address = serializers.SerializerMethodField()
    items_count = serializers.SerializerMethodField()
    stores = serializers.SerializerMethodField()
    notes = serializers.CharField(source="delivery.order.notes", read_only=True)
    seconds_left = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryOffer
        fields = [
            "id",
            "delivery_id",
            "order_id",
            "status",
            "round",
            "rank",
            "expires_at",
            "seconds_left",
            "fee",
            "buyer_address",
            "items_count",
            "notes",
            "stores",
        ]
        read_only_fields = fields

    def get_fee(self, obj):
        return money_str(obj.delivery.fee)

    def get_seconds_left(self, obj):
        if obj.status != DeliveryOffer.Status.OFFERED:
            return 0
        from django.utils import timezone

        left = (obj.expires_at - timezone.now()).total_seconds()
        return max(0, int(left))

    def get_buyer_address(self, obj):
        order = obj.delivery.order
        if order.address_text:
            return order.address_text
        address = order.address
        if address is None:
            return ""
        return f"{address.line1} {address.details}".strip()

    def get_items_count(self, obj):
        return sum(
            item.quantity
            for sub in obj.delivery.order.sub_orders.all()
            if sub.status not in SubOrder.VOID_STATUSES
            for item in sub.items.all()
        )

    def get_stores(self, obj):
        return [
            {
                "sub_order_id": sub.id,
                "name": sub.store.name,
                "address": sub.store.address_text,
                "phone": sub.store.phone,
            }
            for sub in obj.delivery.order.sub_orders.all()
            if sub.status not in SubOrder.VOID_STATUSES
        ]


class DeliveryHandoverSerializer(serializers.ModelSerializer):
    from_name = serializers.CharField(source="from_driver.full_name", read_only=True)
    to_name = serializers.CharField(source="to_driver.full_name", read_only=True)
    by_name = serializers.CharField(source="by.full_name", read_only=True)

    class Meta:
        model = DeliveryHandover
        fields = [
            "id",
            "from_driver",
            "from_name",
            "to_driver",
            "to_name",
            "by",
            "by_name",
            "reason",
            "was_picked_up",
            "created_at",
        ]
        read_only_fields = fields


class PickupSerializer(serializers.Serializer):
    """One store's slice; with no id, everything that is ready right now."""

    sub_order = serializers.IntegerField(required=False, allow_null=True)


class ReassignSerializer(serializers.Serializer):
    driver = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role=User.Role.DRIVER)
    )
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255)


class AvailabilitySerializer(serializers.Serializer):
    is_available = serializers.BooleanField()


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
    rider = serializers.SerializerMethodField()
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
            "rider",
        ]
        read_only_fields = fields

    def get_rider(self, obj):
        """Only on the order itself, and only for the people on it.

        List views do not pass `include_rider`, so a list never carries a
        rider's number.
        """
        if not self.context.get("include_rider"):
            return None
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None:
            return None
        return services.rider_card_for(user, obj)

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


# ---------------------------------------------------------------------------
# Verification, policies, reports
# ---------------------------------------------------------------------------


class VerificationDecisionSerializer(serializers.Serializer):
    """What an admin sends to move a store or a rider through review."""

    status = serializers.ChoiceField(choices=VerificationStatus.choices)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class DriverProfileSerializer(serializers.ModelSerializer):
    phone = serializers.CharField(source="user.phone", read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = DriverProfile
        fields = [
            "id",
            "user",
            "phone",
            "full_name",
            "vehicle",
            "verification_status",
            "verification_reason",
            "verified_at",
        ]
        read_only_fields = [
            "id",
            "user",
            "phone",
            "full_name",
            "verification_status",
            "verification_reason",
            "verified_at",
        ]


class PolicySerializer(serializers.ModelSerializer):
    """One policy page, with its text."""

    class Meta:
        model = Policy
        fields = [
            "id",
            "slug",
            "title_ar",
            "title_en",
            "audience",
            "version",
            "body_ar",
            "is_draft",
            "updated_at",
        ]
        read_only_fields = fields


class PolicySummarySerializer(serializers.ModelSerializer):
    """The list of policies, without the body."""

    requires_acceptance = serializers.BooleanField(read_only=True)

    class Meta:
        model = Policy
        fields = [
            "id",
            "slug",
            "title_ar",
            "title_en",
            "audience",
            "version",
            "requires_acceptance",
            "is_draft",
        ]
        read_only_fields = fields


class PolicyAcceptanceSerializer(serializers.ModelSerializer):
    policy_slug = serializers.CharField(source="policy.slug", read_only=True)

    class Meta:
        model = PolicyAcceptance
        fields = ["id", "policy", "policy_slug", "version", "accepted_at"]
        read_only_fields = fields


class ReportCreateSerializer(serializers.ModelSerializer):
    """A report is about one store or one product, never both."""

    class Meta:
        model = Report
        fields = ["id", "store", "product", "reason", "note", "state", "created_at"]
        read_only_fields = ["id", "state", "created_at"]

    def validate(self, attrs):
        store = attrs.get("store")
        product = attrs.get("product")
        if (store is None) == (product is None):
            raise serializers.ValidationError(
                {"target": "البلاغ لازم يكون عن متجر أو منتج، واحد بس."}
            )
        if product is not None and store is None:
            attrs["store"] = product.store
        return attrs


class ReportSerializer(serializers.ModelSerializer):
    reporter_phone = serializers.CharField(source="reporter.phone", read_only=True)
    store_name = serializers.CharField(source="store.name", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    handled_by_phone = serializers.CharField(source="handled_by.phone", read_only=True)

    class Meta:
        model = Report
        fields = [
            "id",
            "reporter",
            "reporter_phone",
            "store",
            "store_name",
            "product",
            "product_name",
            "reason",
            "note",
            "state",
            "action_taken",
            "resolution_note",
            "handled_by",
            "handled_by_phone",
            "handled_at",
            "created_at",
        ]
        read_only_fields = fields


class ReportActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=Report.Action.choices)
    note = serializers.CharField(required=False, allow_blank=True, default="")


class VerificationCheckSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    store_name = serializers.CharField(source="store.name", read_only=True)
    driver_phone = serializers.CharField(source="driver.phone", read_only=True)
    expired = serializers.BooleanField(read_only=True)
    expiring_soon = serializers.BooleanField(read_only=True)
    days_left = serializers.IntegerField(read_only=True)

    class Meta:
        model = VerificationCheck
        fields = [
            "id",
            "store",
            "store_name",
            "driver",
            "driver_phone",
            "kind",
            "kind_label",
            "reference",
            "checked_at",
            "expires_at",
            "expired",
            "expiring_soon",
            "days_left",
            "note",
        ]
        read_only_fields = ["id", "expired", "expiring_soon", "days_left"]


class VerificationCheckCreateSerializer(serializers.Serializer):
    """What an admin fills in after making the check. No document is uploaded."""

    store = serializers.PrimaryKeyRelatedField(
        queryset=Store.objects.all(), required=False, allow_null=True
    )
    driver = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    kind = serializers.ChoiceField(choices=VerificationCheck.Kind.choices)
    reference = serializers.CharField(max_length=120)
    checked_at = serializers.DateField(required=False, allow_null=True)
    expires_at = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if (attrs.get("store") is None) == (attrs.get("driver") is None):
            raise serializers.ValidationError(
                {"target": "الشهادة تخص متجر أو مندوب، واحد بس."}
            )
        driver = attrs.get("driver")
        if driver is not None and driver.role != User.Role.DRIVER:
            raise serializers.ValidationError({"driver": "That user is not a driver."})
        return attrs


class VerificationDocumentSerializer(serializers.ModelSerializer):
    """Metadata only. The file has no URL and this never returns one."""

    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    has_file = serializers.BooleanField(read_only=True)
    user_phone = serializers.CharField(source="user.phone", read_only=True)
    reviewed_by_phone = serializers.CharField(source="reviewed_by.phone", read_only=True)

    class Meta:
        model = VerificationDocument
        fields = [
            "id",
            "user",
            "user_phone",
            "kind",
            "kind_label",
            "original_name",
            "content_type",
            "byte_size",
            "uploaded_at",
            "review",
            "review_note",
            "reviewed_by",
            "reviewed_by_phone",
            "reviewed_at",
            "purged_at",
            "has_file",
        ]
        read_only_fields = fields


class VerificationDocumentUploadSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=VerificationDocument.Kind.choices)
    file = serializers.FileField()


class RiderProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    missing = serializers.ListField(source="missing_profile_fields", read_only=True)
    photo_url = serializers.SerializerMethodField()
    city = serializers.SerializerMethodField()

    class Meta:
        model = DriverProfile
        fields = [
            "id",
            "full_name",
            "phone",
            "city",
            "vehicle",
            "vehicle_plate",
            "photo_url",
            "is_available",
            "verification_status",
            "verification_reason",
            "verified_at",
            "missing",
        ]
        read_only_fields = fields

    def get_photo_url(self, obj):
        # a path on this API, never a public file URL
        return f"/api/riders/{obj.user_id}/photo/" if obj.photo else None

    def get_city(self, obj):
        return obj.user.city.name if obj.user.city_id else None


class RiderProfileUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    vehicle = serializers.CharField(required=False, allow_blank=True, max_length=60)
    vehicle_plate = serializers.CharField(required=False, allow_blank=True, max_length=30)
    photo = serializers.FileField(required=False)
