"""Django admin for every model in the app.

The admin is the back office for the first pass: you can watch an order move
through its states and see the ledger lines that each step creates.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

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
    PaymentWebhookEvent,
    PhoneOTP,
    Policy,
    PolicyAcceptance,
    Product,
    ProhibitedCategory,
    ProhibitedKeyword,
    Rating,
    Report,
    Settlement,
    Store,
    SubOrder,
    Subscription,
    Transaction,
    User,
    VerificationCheck,
    VerificationDocument,
    VerificationStatus,
    Wallet,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("phone",)
    list_display = ("phone", "full_name", "role", "city", "is_active", "is_staff", "date_joined")
    list_filter = ("role", "is_active", "is_staff", "city")
    search_fields = ("phone", "full_name", "email")
    fieldsets = (
        (None, {"fields": ("phone", "password")}),
        ("Profile", {"fields": ("full_name", "email", "role", "city")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("phone", "full_name", "role", "city", "password1", "password2"),
            },
        ),
    )


@admin.register(PhoneOTP)
class PhoneOTPAdmin(admin.ModelAdmin):
    list_display = ("phone", "purpose", "attempts", "expires_at", "consumed_at", "created_at")
    list_filter = ("purpose", "created_at")
    search_fields = ("phone",)
    readonly_fields = ("code_hash", "created_at", "updated_at")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "name_ar", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "name_ar", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "owner",
        "city",
        "verification_status",
        "is_active",
        "is_open",
        "created_at",
    )
    list_filter = ("verification_status", "city", "is_active", "is_open")
    search_fields = ("name", "owner__phone", "owner__full_name")
    autocomplete_fields = ("owner",)
    readonly_fields = ("verified_at", "verified_by")
    actions = ("mark_verified", "mark_rejected", "send_back_to_review")

    @admin.action(description="Mark selected stores verified")
    def mark_verified(self, request, queryset):
        done, refused = 0, []
        for store in queryset:
            try:
                services.set_store_verification(
                    store, VerificationStatus.VERIFIED, "", request.user
                )
                done += 1
            except Exception as exc:  # the terms are not accepted yet
                refused.append(f"{store.name}: {exc}")
        self.message_user(request, f"{done} store(s) verified. " + " ".join(refused))

    @admin.action(description="Mark selected stores rejected")
    def mark_rejected(self, request, queryset):
        for store in queryset:
            services.set_store_verification(
                store,
                VerificationStatus.REJECTED,
                "لم يستوفِ شروط سوق. راجع فريق الدعم.",
                request.user,
            )
        self.message_user(request, f"{queryset.count()} store(s) rejected.")

    @admin.action(description="Send selected stores back to review")
    def send_back_to_review(self, request, queryset):
        for store in queryset:
            services.set_store_verification(store, VerificationStatus.PENDING, "", request.user)
        self.message_user(request, f"{queryset.count()} store(s) back under review.")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "price", "unit", "category", "is_available")
    list_filter = ("is_available", "store__city", "store__verification_status")
    search_fields = ("name", "store__name")
    list_select_related = ("store",)


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "line1", "city", "is_default")
    list_filter = ("city", "is_default")
    search_fields = ("user__phone", "line1")


class SubOrderInline(admin.TabularInline):
    model = SubOrder
    extra = 0
    fields = ("store", "status", "goods_total", "refunded_amount", "accept_deadline", "rejection_reason")
    readonly_fields = ("accept_deadline",)


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ("method", "status", "amount", "provider_reference", "paid_at")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "buyer",
        "city",
        "status",
        "goods_total",
        "platform_fee",
        "delivery_fee",
        "total",
        "refunded_total",
        "created_at",
    )
    list_filter = ("status", "city", "created_at")
    search_fields = ("id", "buyer__phone", "buyer__full_name")
    date_hierarchy = "created_at"
    inlines = [SubOrderInline, PaymentInline]
    readonly_fields = ("created_at", "updated_at", "paid_at", "delivered_at", "closed_at")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = ("product", "product_name", "unit_price", "quantity", "line_total")
    readonly_fields = ("line_total",)


@admin.register(SubOrder)
class SubOrderAdmin(admin.ModelAdmin):
    list_display = ("id", "order", "store", "status", "goods_total", "refunded_amount", "accept_deadline")
    list_filter = ("status", "store")
    search_fields = ("order__id", "store__name")
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("sub_order", "product_name", "unit_price", "quantity", "line_total")
    search_fields = ("product_name",)


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "order",
        "driver",
        "status",
        "fee",
        "offer_round",
        "needs_attention",
        "assigned_at",
        "delivered_at",
    )
    list_filter = ("status", "needs_attention")
    search_fields = ("order__id", "driver__phone")


@admin.register(DeliveryOffer)
class DeliveryOfferAdmin(admin.ModelAdmin):
    """The offer trail: who was asked, in what order, and what they said."""

    list_display = (
        "id",
        "delivery",
        "driver",
        "round",
        "rank",
        "status",
        "expires_at",
        "responded_at",
    )
    list_filter = ("status", "round")
    search_fields = ("delivery__order__id", "driver__phone")
    readonly_fields = ("created_at", "updated_at")


@admin.register(DeliveryHandover)
class DeliveryHandoverAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "delivery",
        "from_driver",
        "to_driver",
        "was_picked_up",
        "by",
        "created_at",
    )
    search_fields = ("delivery__order__id", "from_driver__phone", "to_driver__phone")

    def has_add_permission(self, request):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "order", "method", "status", "amount", "paid_at")
    list_filter = ("method", "status")
    search_fields = ("order__id", "provider_reference")


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("user", "balance", "currency", "updated_at")
    search_fields = ("user__phone", "user__full_name")


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "wallet", "kind", "direction", "amount", "balance_after", "order", "created_at")
    list_filter = ("kind", "direction", "created_at")
    search_fields = ("wallet__user__phone", "reference", "note")
    date_hierarchy = "created_at"


@admin.register(Settlement)
class SettlementAdmin(admin.ModelAdmin):
    list_display = ("id", "payee", "amount", "status", "paid_at", "created_at")
    list_filter = ("status",)
    search_fields = ("payee__phone", "reference")


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ("order", "rater", "ratee", "store", "driver", "score", "created_at")
    list_filter = ("score",)
    search_fields = ("order__id", "rater__phone", "ratee__phone")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "plan", "amount", "starts_at", "ends_at", "is_active", "auto_renew")
    list_filter = ("plan", "is_active", "auto_renew")
    search_fields = ("user__phone",)


@admin.register(DriverProfile)
class DriverProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "vehicle",
        "is_available",
        "verification_status",
        "verified_at",
        "created_at",
    )
    list_filter = ("verification_status", "is_available")
    search_fields = ("user__phone", "user__full_name")
    readonly_fields = ("verified_at", "verified_by")
    actions = ("mark_verified", "mark_rejected")

    @admin.action(description="Mark selected riders verified")
    def mark_verified(self, request, queryset):
        done, refused = 0, []
        for profile in queryset.select_related("user"):
            try:
                services.set_driver_verification(
                    profile.user, VerificationStatus.VERIFIED, "", request.user
                )
                done += 1
            except Exception as exc:
                refused.append(f"{profile.user.phone}: {exc}")
        self.message_user(request, f"{done} rider(s) verified. " + " ".join(refused))

    @admin.action(description="Mark selected riders rejected")
    def mark_rejected(self, request, queryset):
        for profile in queryset.select_related("user"):
            services.set_driver_verification(
                profile.user,
                VerificationStatus.REJECTED,
                "لم يستوفِ شروط سوق. راجع فريق الدعم.",
                request.user,
            )
        self.message_user(request, f"{queryset.count()} rider(s) rejected.")


class ProhibitedKeywordInline(admin.TabularInline):
    model = ProhibitedKeyword
    extra = 1
    fields = ("term", "is_active")


@admin.register(ProhibitedCategory)
class ProhibitedCategoryAdmin(admin.ModelAdmin):
    list_display = ("name_ar", "name", "slug", "is_active", "keyword_count")
    list_filter = ("is_active",)
    search_fields = ("name", "name_ar", "slug")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ProhibitedKeywordInline]

    @admin.display(description="keywords")
    def keyword_count(self, obj):
        return obj.keywords.count()


@admin.register(ProhibitedKeyword)
class ProhibitedKeywordAdmin(admin.ModelAdmin):
    list_display = ("term", "category", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("term", "term_normalized")


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "reason",
        "store",
        "product",
        "reporter",
        "state",
        "action_taken",
        "created_at",
    )
    list_filter = ("state", "reason", "action_taken", "created_at")
    search_fields = ("store__name", "product__name", "reporter__phone", "note")
    readonly_fields = ("handled_by", "handled_at", "action_taken", "state", "resolution_note")
    actions = ("unpublish_product", "suspend_store", "dismiss_reports")

    @admin.action(description="Unpublish the reported product")
    def unpublish_product(self, request, queryset):
        for report in queryset:
            if report.product_id:
                services.resolve_report(report, Report.Action.UNPUBLISH_PRODUCT, request.user)
        self.message_user(request, "Reported products unpublished.")

    @admin.action(description="Suspend the reported store")
    def suspend_store(self, request, queryset):
        for report in queryset:
            services.resolve_report(report, Report.Action.SUSPEND_STORE, request.user)
        self.message_user(request, "Reported stores suspended.")

    @admin.action(description="Dismiss the selected reports")
    def dismiss_reports(self, request, queryset):
        for report in queryset:
            services.resolve_report(report, Report.Action.DISMISS, request.user)
        self.message_user(request, "Reports dismissed.")


@admin.register(Policy)
class PolicyAdmin(admin.ModelAdmin):
    list_display = ("title_ar", "slug", "audience", "version", "is_active", "updated_at")
    list_filter = ("audience", "is_active")
    search_fields = ("title_ar", "title_en", "slug", "body_ar")


@admin.register(PolicyAcceptance)
class PolicyAcceptanceAdmin(admin.ModelAdmin):
    list_display = ("user", "policy", "version", "accepted_at", "ip_address")
    list_filter = ("policy", "accepted_at")
    search_fields = ("user__phone", "policy__slug")
    readonly_fields = ("user", "policy", "version", "accepted_at", "ip_address")

    def has_add_permission(self, request):
        return False


@admin.register(VerificationCheck)
class VerificationCheckAdmin(admin.ModelAdmin):
    list_display = ("kind", "store", "driver", "reference", "checked_at", "expires_at", "checked_by")
    list_filter = ("kind", "checked_at")
    search_fields = ("reference", "store__name", "driver__phone")
    readonly_fields = ("checked_by", "created_at", "updated_at")


@admin.register(VerificationDocument)
class VerificationDocumentAdmin(admin.ModelAdmin):
    """Metadata in the back office; the bytes only through the staff endpoint."""

    list_display = ("user", "kind", "original_name", "byte_size", "uploaded_at", "review", "purged_at")
    list_filter = ("kind", "review")
    search_fields = ("user__phone", "user__full_name", "original_name")
    readonly_fields = (
        "user",
        "kind",
        "original_name",
        "content_type",
        "byte_size",
        "uploaded_at",
        "review",
        "review_note",
        "reviewed_by",
        "reviewed_at",
        "purged_at",
        "has_file",
    )

    def has_add_permission(self, request):
        return False

    def has_file(self, obj):
        return obj.has_file

    @admin.display(description="file")
    def file_state(self, obj):
        if obj.purged_at:
            return "deleted (metadata kept)"
        return "on file" if obj.file else "missing"


@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(admin.ModelAdmin):
    """Every callback a gateway sent, and what we did with it."""

    list_display = ("provider", "event_id", "order", "outcome", "processed", "received_at")
    list_filter = ("provider", "outcome", "processed", "received_at")
    search_fields = ("event_id", "order__id")
    readonly_fields = (
        "provider",
        "event_id",
        "order",
        "payload",
        "received_at",
        "processed",
        "outcome",
    )

    def has_add_permission(self, request):
        return False
