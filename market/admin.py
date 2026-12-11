"""Django admin for every model in the app.

The admin is the back office for the first pass: you can watch an order move
through its states and see the ledger lines that each step creates.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import (
    Address,
    City,
    Delivery,
    Order,
    OrderItem,
    Payment,
    PhoneOTP,
    Product,
    Rating,
    Settlement,
    Store,
    SubOrder,
    Subscription,
    Transaction,
    User,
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
    list_display = ("name", "owner", "city", "is_active", "is_open", "created_at")
    list_filter = ("city", "is_active", "is_open")
    search_fields = ("name", "owner__phone", "owner__full_name")
    autocomplete_fields = ("owner",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "price", "unit", "is_available")
    list_filter = ("is_available", "store__city")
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
    list_display = ("id", "order", "driver", "status", "fee", "assigned_at", "delivered_at")
    list_filter = ("status",)
    search_fields = ("order__id", "driver__phone")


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
