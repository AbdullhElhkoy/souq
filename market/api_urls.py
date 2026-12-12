from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import auth_views, views

urlpatterns = [
    # auth
    path("", views.ApiRootView.as_view(), name="api-root"),
    path("auth/request-otp/", auth_views.RequestOTPView.as_view(), name="auth-request-otp"),
    path("auth/verify-otp/", auth_views.VerifyOTPView.as_view(), name="auth-verify-otp"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", auth_views.MeView.as_view(), name="auth-me"),
    # catalogue
    path("cities/", views.CityListView.as_view(), name="city-list"),
    path("payment-methods/", views.PaymentMethodsView.as_view(), name="payment-methods"),
    path("stores/", views.StoreListCreateView.as_view(), name="store-list"),
    path("stores/<int:pk>/", views.StoreDetailView.as_view(), name="store-detail"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/new/", views.ProductCreateView.as_view(), name="product-create"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),
    # verification, policies, reports
    path("verification/", views.MyVerificationView.as_view(), name="my-verification"),
    path("policies/", views.PolicyListView.as_view(), name="policy-list"),
    path("policies/mine/", views.MyPoliciesView.as_view(), name="policy-mine"),
    path("policies/<slug:slug>/", views.PolicyDetailView.as_view(), name="policy-detail"),
    path(
        "policies/<slug:slug>/accept/",
        views.PolicyAcceptView.as_view(),
        name="policy-accept",
    ),
    path("reports/", views.ReportListCreateView.as_view(), name="report-list"),
    path("verification/document/", views.MyDocumentView.as_view(), name="my-document"),
    path(
        "admin/documents/",
        views.AdminDocumentListView.as_view(),
        name="admin-document-list",
    ),
    path(
        "admin/documents/<int:pk>/file/",
        views.AdminDocumentDownloadView.as_view(),
        name="admin-document-file",
    ),
    path(
        "admin/stores/<int:pk>/verification/",
        views.AdminStoreVerificationView.as_view(),
        name="admin-store-verification",
    ),
    path("admin/checks/", views.AdminVerificationCheckView.as_view(), name="admin-checks"),
    path("admin/drivers/", views.AdminDriverListView.as_view(), name="admin-driver-list"),
    path(
        "admin/drivers/<int:pk>/verification/",
        views.AdminDriverVerificationView.as_view(),
        name="admin-driver-verification",
    ),
    path(
        "admin/reports/<int:pk>/action/",
        views.AdminReportActionView.as_view(),
        name="admin-report-action",
    ),
    # rider
    path("rider/dashboard/", views.RiderDashboardView.as_view(), name="rider-dashboard"),
    path("rider/offers/", views.RiderOffersView.as_view(), name="rider-offers"),
    path(
        "rider/offers/<int:pk>/<str:action>/",
        views.RiderOfferRespondView.as_view(),
        name="rider-offer-respond",
    ),
    path(
        "rider/availability/",
        views.RiderAvailabilityView.as_view(),
        name="rider-availability",
    ),
    path("rider/profile/", views.RiderProfileView.as_view(), name="rider-profile"),
    path("riders/<int:pk>/photo/", views.RiderPhotoView.as_view(), name="rider-photo"),
    # seller
    path("seller/dashboard/", views.SellerDashboardView.as_view(), name="seller-dashboard"),
    # orders
    path("orders/", views.OrderListCreateView.as_view(), name="order-list"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:pk>/pay/", views.OrderPayView.as_view(), name="order-pay"),
    path("orders/<int:pk>/split/", views.OrderSplitView.as_view(), name="order-split"),
    path("orders/<int:pk>/rider/", views.OrderRiderView.as_view(), name="order-rider"),
    path(
        "orders/<int:pk>/assign-driver/",
        views.OrderAssignDriverView.as_view(),
        name="order-assign-driver",
    ),
    path(
        "orders/<int:pk>/riders/",
        views.OrderRiderCandidatesView.as_view(),
        name="order-riders",
    ),
    path(
        "orders/<int:pk>/dispatch/",
        views.OrderDispatchView.as_view(),
        name="order-dispatch",
    ),
    path("orders/<int:pk>/rate/", views.OrderRateView.as_view(), name="order-rate"),
    path("orders/<int:pk>/pay/intent/", views.PaymentIntentView.as_view(), name="order-pay-intent"),
    path("orders/<int:pk>/refund/", views.OrderRefundView.as_view(), name="order-refund"),
    path(
        "payments/webhook/<str:provider>/",
        views.PaymentWebhookView.as_view(),
        name="payment-webhook",
    ),
    path(
        "payments/fake/simulate/<int:pk>/",
        views.FakeCheckoutView.as_view(),
        name="payment-fake-simulate",
    ),
    path("sub-orders/", views.SubOrderListView.as_view(), name="sub-order-list"),
    path("sub-orders/<int:pk>/", views.SubOrderDetailView.as_view(), name="sub-order-detail"),
    path(
        "sub-orders/<int:pk>/advance/",
        views.SubOrderAdvanceView.as_view(),
        name="sub-order-advance",
    ),
    path(
        "sub-orders/<int:pk>/reject/", views.SubOrderRejectView.as_view(), name="sub-order-reject"
    ),
    path("deliveries/<int:pk>/", views.DeliveryDetailView.as_view(), name="delivery-detail"),
    path(
        "deliveries/<int:pk>/pickup/",
        views.DeliveryPickupView.as_view(),
        name="delivery-pickup",
    ),
    path(
        "deliveries/<int:pk>/reassign/",
        views.DeliveryReassignView.as_view(),
        name="delivery-reassign",
    ),
    path(
        "admin/deliveries/",
        views.AdminUnassignedDeliveriesView.as_view(),
        name="admin-deliveries",
    ),
    path(
        "deliveries/<int:pk>/deliver/",
        views.DeliveryDeliverView.as_view(),
        name="delivery-deliver",
    ),
]
