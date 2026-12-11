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
    # rider
    path("rider/dashboard/", views.RiderDashboardView.as_view(), name="rider-dashboard"),
    # seller
    path("seller/dashboard/", views.SellerDashboardView.as_view(), name="seller-dashboard"),
    # orders
    path("orders/", views.OrderListCreateView.as_view(), name="order-list"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:pk>/pay/", views.OrderPayView.as_view(), name="order-pay"),
    path("orders/<int:pk>/split/", views.OrderSplitView.as_view(), name="order-split"),
    path(
        "orders/<int:pk>/assign-driver/",
        views.OrderAssignDriverView.as_view(),
        name="order-assign-driver",
    ),
    path("orders/<int:pk>/rate/", views.OrderRateView.as_view(), name="order-rate"),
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
        "deliveries/<int:pk>/deliver/",
        views.DeliveryDeliverView.as_view(),
        name="delivery-deliver",
    ),
]
