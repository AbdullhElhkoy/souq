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
from django.db.models import F
from django.utils import timezone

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


class Store(TimeStampedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="stores")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="stores")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    address_text = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)
    is_open = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="unique_store_name_per_owner"),
        ]

    def __str__(self):
        return f"{self.name} - {self.city}"


class Product(TimeStampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="products")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES)
    unit = models.CharField(max_length=30, blank=True, help_text="e.g. kilo, piece, box")
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["store__name", "name"]

    def __str__(self):
        return f"{self.name} ({self.price} EGP)"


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

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "deliveries"

    def __str__(self):
        return f"Delivery for order #{self.order_id} ({self.get_status_display()})"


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
