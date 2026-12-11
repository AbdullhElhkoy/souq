from django.urls import path

from . import views

urlpatterns = [
    path("", views.ApiRoot.as_view(), name="api-root"),
    path("cities/", views.CityListView.as_view(), name="city-list"),
    path("stores/", views.StoreListCreateView.as_view(), name="store-list"),
    path("stores/<int:pk>/", views.StoreDetailView.as_view(), name="store-detail"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/new/", views.ProductCreateView.as_view(), name="product-create"),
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
    path("sub-orders/<int:pk>/", views.SubOrderDetailView.as_view(), name="sub-order-detail"),
    path(
        "sub-orders/<int:pk>/advance/",
        views.SubOrderAdvanceView.as_view(),
        name="sub-order-advance",
    ),
    path(
        "sub-orders/<int:pk>/reject/", views.SubOrderRejectView.as_view(), name="sub-order-reject"
    ),
    path(
        "deliveries/<int:pk>/deliver/",
        views.DeliveryDeliverView.as_view(),
        name="delivery-deliver",
    ),
]
