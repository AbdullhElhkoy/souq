"""Domain models for سوق (Souq), a hyperlocal marketplace.

Shape of the business:
  * a buyer fills one cart from up to 3 local stores in their city
  * each store gets its own SubOrder, and can accept, reject or time out on it
  * one delivery rider collects from every store in the order
  * all buyer money lands in the platform account first, then is split in an
    internal ledger (Wallet + Transaction) between store, rider and platform
  * payouts to stores and riders happen periodically (Settlement)

All money is Decimal with 2 places, currency EGP.
"""

from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction as db_transaction
from django.db.models import F, Q
from django.utils import timezone

from .documents import (
    document_upload_path,
    private_document_storage,
    rider_photo_path,
    rider_photo_storage,
)

#: how many days before a verification check expires we warn the seller/rider
VERIFICATION_EXPIRY_WARNING_DAYS = 30

MONEY_MAX_DIGITS = 12
MONEY_DECIMAL_PLACES = 2
ZERO = Decimal("0.00")


def money(value) -> Decimal:
    """Coerce anything to a 2-place Decimal."""
    return Decimal(value).quantize(Decimal("0.01"))


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# ---------------------------------------------------------------------------
# People and places
# ---------------------------------------------------------------------------


class City(TimeStampedModel):
    name = models.CharField(max_length=100)
    name_ar = models.CharField(max_length=100, blank=True)
    slug = models.SlugField(max_length=100, unique=True)
    # Simple decimals on purpose: PostGIS can be added later without a rewrite.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "cities"

    def __str__(self):
        return self.name_ar or self.name


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, phone, password, **extra_fields):
        if not phone:
            raise ValueError("A phone number is required")
        user = self.model(phone=phone, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, phone, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.BUYER)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(phone, password, **extra_fields)

    def create_superuser(self, phone, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True")
        return self._create_user(phone, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """One table for everybody; `role` says what they do."""

    class Role(models.TextChoices):
        BUYER = "buyer", "Buyer"
        SELLER = "seller", "Seller"
        DRIVER = "driver", "Driver"
        ADMIN = "admin", "Platform admin"

    phone = models.CharField(max_length=20, unique=True)
    full_name = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.BUYER)
    city = models.ForeignKey(City, null=True, blank=True, on_delete=models.SET_NULL, related_name="users")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["phone"]

    def __str__(self):
        return f"{self.full_name or self.phone} ({self.get_role_display()})"

    @property
    def is_seller(self):
        return self.role == self.Role.SELLER

    @property
    def is_driver(self):
        return self.role == self.Role.DRIVER


class VerificationStatus(models.TextChoices):
    """The review state of a store or a rider. Only `verified` may trade."""

    PENDING = "pending", "Pending review"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"


class Store(TimeStampedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="stores")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="stores")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    address_text = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    # the seller's own details, shown to the buyer before contracting
    email = models.EmailField(blank=True)
    commercial_register_no = models.CharField(max_length=60, blank=True)
    tax_card_no = models.CharField(max_length=60, blank=True)
    is_active = models.BooleanField(default=True)
    is_open = models.BooleanField(default=True)
    # review state: a new store starts pending and may not publish or trade
    verification_status = models.CharField(
        max_length=10, choices=VerificationStatus.choices, default=VerificationStatus.PENDING
    )
    verification_reason = models.CharField(
        max_length=255, blank=True, help_text="Shown to the seller: why it was rejected"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="store_verifications",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="unique_store_name_per_owner"),
        ]

    def __str__(self):
        return f"{self.name} - {self.city}"

    @property
    def is_verified(self) -> bool:
        return self.verification_status == VerificationStatus.VERIFIED


class DriverProfile(TimeStampedModel):
    """The rider side of a user: what they ride, and whether they may work.

    A rider with no profile, or with a status other than `verified`, cannot be
    assigned an order and cannot pick one up. Verification is a review by the
    platform team; no document upload yet.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="driver_profile"
    )
    vehicle = models.CharField(max_length=60, blank=True, help_text="motorcycle, car, bicycle...")
    vehicle_plate = models.CharField(max_length=30, blank=True)
    #: private on disk; shown to the buyer and the seller of a live order
    photo = models.FileField(
        upload_to=rider_photo_path, storage=rider_photo_storage, max_length=255, blank=True
    )
    is_available = models.BooleanField(
        default=True,
        help_text="The rider's own switch: off means no new offers, live trips carry on",
    )
    verification_status = models.CharField(
        max_length=10, choices=VerificationStatus.choices, default=VerificationStatus.PENDING
    )
    verification_reason = models.CharField(
        max_length=255, blank=True, help_text="Shown to the rider: why it was rejected"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="driver_verifications",
    )

    class Meta:
        ordering = ["user_id"]
        verbose_name = "driver profile"
        verbose_name_plural = "driver profiles"

    def __str__(self):
        return f"{self.user_id} ({self.get_verification_status_display()})"

    @property
    def is_verified(self) -> bool:
        return self.verification_status == VerificationStatus.VERIFIED

    @property
    def missing_profile_fields(self) -> list:
        """What a rider still has to fill in before the platform can verify them."""
        missing = []
        if not (self.user.full_name or "").strip():
            missing.append("full_name")
        if not (self.vehicle or "").strip():
            missing.append("vehicle")
        if not (self.vehicle_plate or "").strip():
            missing.append("vehicle_plate")
        if not self.photo:
            missing.append("photo")
        return missing


class VerificationDocument(TimeStampedModel):
    """The one paper an account has on file, and what is left of it afterwards.

    A seller or a rider uploads a PDF or an image with a declared type. A new
    upload replaces the old one (the old bytes are deleted at that moment). The
    file is private: it lives outside the web root, has no URL, and is readable
    only through a staff-only endpoint.

    Seven days after the account is verified, `purge_verification_documents`
    deletes the bytes and keeps this row, so what was checked, when, by whom and
    until when all survive the document itself.
    """

    class Kind(models.TextChoices):
        POLICE_CLEARANCE = "police_clearance", "Police clearance (فيش وتشغيل)"
        COMMERCIAL_REGISTER = "commercial_register", "Commercial register"
        OTHER = "other", "Something else"

    class Review(models.TextChoices):
        PENDING = "pending", "Not reviewed yet"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="verification_document"
    )
    kind = models.CharField(max_length=30, choices=Kind.choices)
    file = models.FileField(
        upload_to=document_upload_path,
        storage=private_document_storage,
        max_length=255,
        blank=True,
    )
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    byte_size = models.PositiveIntegerField(default=0)
    uploaded_at = models.DateTimeField(default=timezone.now)
    review = models.CharField(max_length=10, choices=Review.choices, default=Review.PENDING)
    review_note = models.CharField(max_length=255, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="documents_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    #: set when the bytes are gone; the metadata above stays
    purged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "verification document"
        verbose_name_plural = "verification documents"

    def __str__(self):
        state = "purged" if self.purged_at else ("on file" if self.file else "empty")
        return f"{self.get_kind_display()} for {self.user_id} ({state})"

    @property
    def has_file(self) -> bool:
        return bool(self.file)


class VerificationCheck(TimeStampedModel):
    """One thing the platform team actually checked, before saying yes.

    The document itself is never stored: only what was checked, the reference
    the admin wrote down, the date of the check and when it runs out. A rider
    needs a police clearance (فيش وتشغيل); a store needs a commercial register
    and a shop visit.
    """

    class Kind(models.TextChoices):
        POLICE_CLEARANCE = "police_clearance", "Police clearance (فيش وتشغيل)"
        COMMERCIAL_REGISTER = "commercial_register", "Commercial register"
        SHOP_VISIT = "shop_visit", "Shop visit"

    #: which checks each side must have before it can be verified
    REQUIRED_FOR_DRIVER = [Kind.POLICE_CLEARANCE]
    REQUIRED_FOR_STORE = [Kind.COMMERCIAL_REGISTER, Kind.SHOP_VISIT]

    store = models.ForeignKey(
        "Store", null=True, blank=True, on_delete=models.CASCADE, related_name="checks"
    )
    driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="verification_checks",
    )
    kind = models.CharField(max_length=30, choices=Kind.choices)
    reference = models.CharField(
        max_length=120, help_text="the number or note the admin wrote down"
    )
    checked_at = models.DateField(default=timezone.localdate)
    expires_at = models.DateField(null=True, blank=True)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="checks_recorded",
    )
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-checked_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(store__isnull=False) | models.Q(driver__isnull=False),
                name="check_targets_something",
            ),
        ]

    def __str__(self):
        target = self.store or self.driver
        return f"{self.get_kind_display()} for {target}"

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at < timezone.localdate()

    @property
    def days_left(self):
        if self.expires_at is None:
            return None
        return (self.expires_at - timezone.localdate()).days

    @property
    def expiring_soon(self) -> bool:
        left = self.days_left
        return left is not None and 0 <= left <= VERIFICATION_EXPIRY_WARNING_DAYS


class Product(TimeStampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="products")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    unit = models.CharField(max_length=30, blank=True, help_text="e.g. kilo, piece, box")
    category = models.CharField(
        max_length=60, blank=True, help_text="what kind of thing this is, e.g. groceries"
    )
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["store__name", "name"]

    def __str__(self):
        return f"{self.name} ({self.price} EGP)"

    def clean(self):
        """Refuse prohibited goods wherever a product is saved, admin included."""
        from .prohibited import check_product

        check_product(self.name, self.category, self.description)


# ---------------------------------------------------------------------------
# Prohibited goods
# ---------------------------------------------------------------------------


class ProhibitedCategory(TimeStampedModel):
    """A kind of thing the platform does not allow, e.g. weapons or tobacco."""

    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    name_ar = models.CharField(max_length=120)
    note = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "prohibited categories"

    def __str__(self):
        return self.name_ar or self.name


class ProhibitedKeyword(TimeStampedModel):
    """A word or phrase that marks a listing as prohibited.

    `term_normalized` is filled in on save so matching does not depend on how
    the seller typed the word (hamza forms, taa marbuta, diacritics, case).
    """

    category = models.ForeignKey(
        ProhibitedCategory, on_delete=models.CASCADE, related_name="keywords"
    )
    term = models.CharField(max_length=80)
    term_normalized = models.CharField(max_length=80, db_index=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category_id", "term"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "term_normalized"], name="unique_keyword_per_category"
            ),
        ]

    def __str__(self):
        return self.term

    def save(self, *args, **kwargs):
        from .prohibited import normalize_text

        self.term_normalized = normalize_text(self.term)
        super().save(*args, **kwargs)


class Address(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=60, blank=True, help_text="Home, work, ...")
    line1 = models.CharField(max_length=255)
    details = models.CharField(max_length=255, blank=True, help_text="Floor, apartment, landmark")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="addresses")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["user_id", "-is_default", "id"]
        verbose_name_plural = "addresses"

    def __str__(self):
        return f"{self.label or 'Address'}: {self.line1}"


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


class Order(TimeStampedModel):
    """One cart. Contains 1..3 SubOrders, one per store.

    `status` mirrors the least-advanced active SubOrder, so the buyer sees one
    headline state for the whole cart.
    """

    class Status(models.TextChoices):
        NEW = "new", "New"
        PAID = "paid", "Paid"
        ACCEPTED = "accepted", "Accepted by stores"
        READY = "ready", "Ready for pickup"
        WITH_DRIVER = "with_driver", "With driver"
        DELIVERED = "delivered", "Delivered"
        CLOSED_AFTER_RATING = "closed_after_rating", "Closed after rating"
        CANCELLED = "cancelled", "Cancelled / fully refunded"

    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders"
    )
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="orders")
    address = models.ForeignKey(
        Address, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders"
    )
    address_text = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    goods_total = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    platform_fee = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    delivery_fee = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    total = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    refunded_total = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    notes = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["buyer", "-created_at"])]

    def __str__(self):
        return f"Order #{self.pk} ({self.get_status_display()})"

    @property
    def store_count(self):
        return self.sub_orders.count()

    @property
    def net_total(self):
        return money(self.total - self.refunded_total)


class SubOrder(TimeStampedModel):
    """The slice of an order that belongs to one store."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        PAID = "paid", "Paid"
        ACCEPTED = "accepted", "Accepted"
        READY = "ready", "Ready"
        WITH_DRIVER = "with_driver", "With driver"
        DELIVERED = "delivered", "Delivered"
        CLOSED_AFTER_RATING = "closed_after_rating", "Closed after rating"
        REJECTED = "rejected", "Rejected or timed out"
        REFUNDED = "refunded", "Refunded"

    # The happy path, in order. Rejection/refund sit outside it.
    FLOW = [
        Status.NEW,
        Status.PAID,
        Status.ACCEPTED,
        Status.READY,
        Status.WITH_DRIVER,
        Status.DELIVERED,
        Status.CLOSED_AFTER_RATING,
    ]
    #: states where the store's money is owed to nobody
    VOID_STATUSES = [Status.REJECTED, Status.REFUNDED]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="sub_orders")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="sub_orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    goods_total = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    refunded_amount = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    rejection_reason = models.CharField(max_length=255, blank=True)
    accept_deadline = models.DateTimeField(
        null=True, blank=True, help_text="Store must accept before this or the slice is refunded"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    picked_up_at = models.DateTimeField(
        null=True, blank=True, help_text="When the rider collected this store's slice"
    )
    delivered_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["order_id", "id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "store"], name="unique_store_per_order"),
        ]

    def __str__(self):
        return f"SubOrder #{self.pk} - {self.store} ({self.get_status_display()})"

    @property
    def is_void(self):
        return self.status in self.VOID_STATUSES

    @property
    def stage(self):
        """Position in the happy path, or -1 for a void slice."""
        try:
            return self.FLOW.index(self.Status(self.status))
        except ValueError:
            return -1


class OrderItem(TimeStampedModel):
    sub_order = models.ForeignKey(SubOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="order_items")
    # snapshots, so later price edits do not rewrite history
    product_name = models.CharField(max_length=150)
    unit_price = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    line_total = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )

    class Meta:
        ordering = ["sub_order_id", "id"]

    def __str__(self):
        return f"{self.quantity} x {self.product_name}"

    def save(self, *args, **kwargs):
        if not self.product_name and self.product_id:
            self.product_name = self.product.name
        if not self.unit_price and self.product_id:
            self.unit_price = self.product.price
        self.line_total = money(Decimal(self.unit_price) * self.quantity)
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


class Delivery(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending driver"
        ASSIGNED = "assigned", "Assigned"
        PICKED_UP = "picked_up", "Picked up"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="delivery")
    driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deliveries",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    # snapshot of what the rider earns for this trip
    fee = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    distance_km = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    reassigned_at = models.DateTimeField(null=True, blank=True)
    #: which pass over the rider list we are on (a new pass after everyone said no)
    offer_round = models.PositiveIntegerField(default=0)
    #: when the next pass may start; null while an offer is live or a rider is on it
    next_offer_at = models.DateTimeField(null=True, blank=True)
    needs_attention = models.BooleanField(
        default=False, help_text="Nobody has taken this trip yet; the platform should look"
    )
    attention_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "deliveries"

    def __str__(self):
        return f"Delivery for order #{self.order_id} ({self.get_status_display()})"

    @property
    def is_live(self) -> bool:
        """Still running: the rider's number is shared while it is."""
        if self.status in (self.Status.DELIVERED, self.Status.CANCELLED):
            return False
        return self.order.status not in (
            Order.Status.DELIVERED,
            Order.Status.CLOSED_AFTER_RATING,
            Order.Status.CANCELLED,
        )


class DeliveryOffer(TimeStampedModel):
    """One rider being asked to take one trip, and what they said.

    Offers go out one at a time, best rider first: rank 1, then rank 2 after a
    decline or a timeout. When the list runs out a new round starts after a
    pause, so an order is never left silently without a rider.
    """

    class Status(models.TextChoices):
        OFFERED = "offered", "Offered"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired (no answer)"
        SUPERSEDED = "superseded", "Given to another rider"
        REASSIGNED = "reassigned", "Taken back from this rider"

    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="offers")
    driver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delivery_offers"
    )
    round = models.PositiveIntegerField(default=1, help_text="Which pass over the rider list")
    rank = models.PositiveIntegerField(default=1, help_text="Position in that pass, 1 is best")
    #: what the ranking saw when it picked this rider
    rating_snapshot = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    live_deliveries_snapshot = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OFFERED)
    expires_at = models.DateTimeField()
    responded_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["delivery", "driver", "round"], name="one_offer_per_driver_per_round"
            ),
            models.UniqueConstraint(
                fields=["delivery"],
                condition=Q(status="offered"),
                name="one_live_offer_per_delivery",
            ),
        ]

    def __str__(self):
        return f"Offer #{self.pk} order {self.delivery.order_id} to {self.driver_id} ({self.status})"

    @property
    def is_live(self) -> bool:
        return self.status == self.Status.OFFERED and self.expires_at > timezone.now()


class DeliveryHandover(TimeStampedModel):
    """A trip changing hands, so both riders' history stays honest.

    The delivery fee is only posted when the trip is delivered, so a handover
    before that moves the fee with the trip and leaves the ledger untouched.
    """

    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="handovers")
    from_driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="handovers_out",
    )
    to_driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="handovers_in",
    )
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="handovers_made",
    )
    reason = models.CharField(max_length=255, blank=True)
    was_picked_up = models.BooleanField(
        default=False, help_text="The goods were already on the old rider's bike"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Order {self.delivery.order_id}: {self.from_driver_id} -> {self.to_driver_id}"


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------


class Payment(TimeStampedModel):
    """What the buyer actually paid (or got back)."""

    class Method(models.TextChoices):
        CASH = "cash", "Cash on delivery"
        CARD = "card", "Card"
        WALLET = "wallet", "Wallet"
        INSTAPAY = "instapay", "InstaPay"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        REFUNDED = "refunded", "Refunded"
        FAILED = "failed", "Failed"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.CASH)
    #: which gateway took this payment ("fake", "manual", "paymob")
    provider = models.CharField(max_length=20, blank=True)
    #: where the buyer is sent to pay; never a secret
    checkout_url = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    amount = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    provider_reference = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_method_display()} {self.amount} EGP ({self.get_status_display()})"


class Wallet(TimeStampedModel):
    """Running balance for one party: a store owner, a rider, or the platform."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wallet")
    balance = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    currency = models.CharField(max_length=3, default="EGP")

    class Meta:
        ordering = ["user_id"]

    def __str__(self):
        return f"Wallet {self.user_id}: {self.balance} {self.currency}"

    def _post(self, amount, direction, kind, order=None, note="", reference=None):
        """Move money, safely.

        The wallet row is locked for the duration and the balance is moved with
        an F() expression, so two concurrent posts cannot read the same balance
        and lose one of the updates. A debit that would go below zero is refused
        here, under the same lock.
        """
        amount = money(amount)
        if amount <= ZERO:
            raise ValueError("Ledger amounts must be positive")
        if reference == "":
            reference = None

        with db_transaction.atomic():
            wallet = Wallet.objects.select_for_update().get(pk=self.pk)

            if direction == Transaction.Direction.CREDIT:
                Wallet.objects.filter(pk=wallet.pk).update(balance=F("balance") + amount)
            else:
                if wallet.balance < amount:
                    raise ValidationError(
                        {
                            "wallet": f"Wallet {wallet.user_id} holds {wallet.balance}, "
                            f"it cannot be debited {amount}."
                        }
                    )
                Wallet.objects.filter(pk=wallet.pk).update(balance=F("balance") - amount)

            wallet.refresh_from_db(fields=["balance"])
            self.balance = wallet.balance

            return Transaction.objects.create(
                wallet=self,
                order=order,
                kind=kind,
                direction=direction,
                amount=amount,
                balance_after=wallet.balance,
                note=note,
                reference=reference,
            )

    def credit(self, amount, kind, **kwargs):
        return self._post(amount, Transaction.Direction.CREDIT, kind, **kwargs)

    def debit(self, amount, kind, **kwargs):
        return self._post(amount, Transaction.Direction.DEBIT, kind, **kwargs)


class Transaction(models.Model):
    """One line of the internal ledger. Every movement of money is a row here."""

    class Direction(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"

    class Kind(models.TextChoices):
        ORDER_PAYMENT = "order_payment", "Buyer payment into platform"
        STORE_EARNING = "store_earning", "Store earning"
        RIDER_EARNING = "rider_earning", "Rider earning"
        PLATFORM_FEE = "platform_fee", "Platform fee"
        REFUND = "refund", "Refund to buyer"
        PAYOUT = "payout", "Payout to bank / wallet"
        SUBSCRIPTION = "subscription", "Subscription charge"
        ADJUSTMENT = "adjustment", "Manual adjustment"

    wallet = models.ForeignKey(Wallet, on_delete=models.CASCADE, related_name="transactions")
    order = models.ForeignKey(
        Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="transactions"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    direction = models.CharField(max_length=10, choices=Direction.choices)
    amount = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    balance_after = models.DecimalField(
        max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES, default=ZERO
    )
    note = models.CharField(max_length=255, blank=True)
    # idempotency key, e.g. "suborder:12:store_earning". Unique, so a duplicate
    # can never be written even if two requests race past the fast-path check.
    reference = models.CharField(max_length=120, blank=True, null=True, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["wallet", "-created_at"])]

    def __str__(self):
        return f"{self.get_direction_display()} {self.amount} ({self.get_kind_display()})"


class Settlement(TimeStampedModel):
    """Periodic payout of a wallet balance to a store or a rider."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    payee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="settlements"
    )
    amount = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    reference = models.CharField(max_length=120, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "settlements"

    def __str__(self):
        return f"Settlement {self.amount} EGP to {self.payee_id} ({self.get_status_display()})"


# ---------------------------------------------------------------------------
# Feedback and subscriptions
# ---------------------------------------------------------------------------


class Rating(TimeStampedModel):
    """Ratings run both ways: buyer -> store, buyer -> rider, store -> buyer."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="ratings")
    rater = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ratings_given"
    )
    ratee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ratings_received"
    )
    store = models.ForeignKey(
        Store, null=True, blank=True, on_delete=models.CASCADE, related_name="ratings"
    )
    driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="driver_ratings",
    )
    score = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["order", "rater", "ratee"], name="one_rating_per_pair"),
        ]

    def __str__(self):
        return f"{self.score}/5 for {self.ratee_id}"


class Report(TimeStampedModel):
    """A buyer (or anyone) flagging a store or one product.

    An admin works the queue: actioning a report unpublishes the product or
    suspends the store, and either way the row keeps who handled it and why.
    """

    class Reason(models.TextChoices):
        PROHIBITED_ITEM = "prohibited_item", "Prohibited item"
        COUNTERFEIT = "counterfeit", "Counterfeit goods"
        SCAM = "scam", "Scam or fraud"
        OFFENSIVE = "offensive", "Offensive content"
        EXPIRED = "expired", "Expired or unsafe goods"
        OTHER = "other", "Something else"

    class State(models.TextChoices):
        OPEN = "open", "Open"
        ACTIONED = "actioned", "Actioned"
        DISMISSED = "dismissed", "Dismissed"

    class Action(models.TextChoices):
        UNPUBLISH_PRODUCT = "unpublish_product", "Product unpublished"
        SUSPEND_STORE = "suspend_store", "Store suspended"
        DISMISS = "dismiss", "No action"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports_made"
    )
    store = models.ForeignKey(
        Store, null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    product = models.ForeignKey(
        Product, null=True, blank=True, on_delete=models.CASCADE, related_name="reports"
    )
    reason = models.CharField(max_length=20, choices=Reason.choices, default=Reason.PROHIBITED_ITEM)
    note = models.CharField(max_length=500, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    action_taken = models.CharField(max_length=30, choices=Action.choices, blank=True)
    resolution_note = models.CharField(max_length=255, blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reports_handled",
    )
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["state", "-created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(store__isnull=False) | models.Q(product__isnull=False),
                name="report_targets_something",
            ),
        ]

    def __str__(self):
        target = self.product or self.store
        return f"{self.get_reason_display()} on {target} ({self.get_state_display()})"


class Subscription(TimeStampedModel):
    """Sellers and riders pay a small recurring fee to be on the platform."""

    class Plan(models.TextChoices):
        STORE_MONTHLY = "store_monthly", "Store - monthly"
        DRIVER_MONTHLY = "driver_monthly", "Driver - monthly"
        STORE_YEARLY = "store_yearly", "Store - yearly"
        DRIVER_YEARLY = "driver_yearly", "Driver - yearly"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscriptions"
    )
    plan = models.CharField(max_length=20, choices=Plan.choices)
    amount = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    auto_renew = models.BooleanField(default=False)

    class Meta:
        ordering = ["-starts_at"]

    def __str__(self):
        return f"{self.user_id} - {self.get_plan_display()}"

    @property
    def is_current(self):
        now = timezone.now()
        return self.is_active and self.starts_at <= now <= self.ends_at


# ---------------------------------------------------------------------------
# Policies
# ---------------------------------------------------------------------------


class Policy(TimeStampedModel):
    """A page of rules the app shows: terms, the prohibited list, privacy.

    The text is a starting draft written for this project, not legal advice.
    """

    class Audience(models.TextChoices):
        ALL = "all", "Everyone"
        BUYER = "buyer", "Buyers"
        SELLER = "seller", "Sellers"
        RIDER = "rider", "Riders"

    slug = models.SlugField(max_length=80, unique=True)
    title_ar = models.CharField(max_length=150)
    title_en = models.CharField(max_length=150, blank=True)
    body_ar = models.TextField()
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.ALL)
    version = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    #: a draft written for this project, not reviewed by a lawyer yet
    is_draft = models.BooleanField(default=True)

    class Meta:
        ordering = ["audience", "slug"]
        verbose_name_plural = "policies"

    def __str__(self):
        return self.title_ar or self.slug

    @property
    def requires_acceptance(self) -> bool:
        return self.audience in (self.Audience.SELLER, self.Audience.RIDER)


class PolicyAcceptance(models.Model):
    """Who accepted which policy, and when. One row per person per policy."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="policy_acceptances"
    )
    policy = models.ForeignKey(Policy, on_delete=models.CASCADE, related_name="acceptances")
    version = models.PositiveSmallIntegerField(default=1)
    accepted_at = models.DateTimeField(default=timezone.now)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-accepted_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "policy"], name="one_acceptance_per_policy"),
        ]

    def __str__(self):
        return f"{self.user_id} accepted {self.policy_id} v{self.version}"


# ---------------------------------------------------------------------------
# Phone login
# ---------------------------------------------------------------------------


class PhoneOTP(TimeStampedModel):
    """A one-time login code for a phone number.

    The code itself is never stored: only a hash of it. Rows are kept after use
    so the rate limits can count them, and a purge command clears old ones.
    """

    class Purpose(models.TextChoices):
        LOGIN = "login", "Login"
        VERIFY_PHONE = "verify_phone", "Verify phone"

    phone = models.CharField(max_length=20, db_index=True)
    purpose = models.CharField(max_length=20, choices=Purpose.choices, default=Purpose.LOGIN)
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "-created_at"])]
        verbose_name = "phone OTP"
        verbose_name_plural = "phone OTPs"

    def __str__(self):
        state = "used" if self.consumed_at else ("expired" if self.is_expired else "live")
        return f"OTP {self.phone} ({state})"

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self) -> bool:
        return self.consumed_at is None and not self.is_expired


class PaymentWebhookEvent(models.Model):
    """Every callback a gateway sends, recorded before it is acted on.

    `(provider, event_id)` is unique, so a repeated callback is recognised and
    answered with "already handled" instead of paying the order twice.
    """

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=120)
    order = models.ForeignKey(
        Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="webhook_events"
    )
    payload = models.JSONField(default=dict, blank=True)
    received_at = models.DateTimeField(default=timezone.now)
    processed = models.BooleanField(default=False)
    outcome = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_id"], name="one_webhook_event_per_provider"
            ),
        ]
        verbose_name = "payment webhook event"
        verbose_name_plural = "payment webhook events"

    def __str__(self):
        return f"{self.provider}:{self.event_id} ({self.outcome or 'received'})"
