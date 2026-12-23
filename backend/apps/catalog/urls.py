from django.urls import path
from rest_framework.routers import SimpleRouter

from . import import_views
from .search import SearchView
from .views import (
    AlternateCodeViewSet,
    DimensionView,
    MaterialCategoryViewSet,
    MaterialViewSet,
    ProductCategoryViewSet,
    ProductViewSet,
    ThirdPartyViewSet,
    UnitViewSet,
)

router = SimpleRouter()
router.register("units", UnitViewSet, basename="catalog-unit")
router.register(
    "material-categories", MaterialCategoryViewSet, basename="catalog-material-category"
)
router.register("product-categories", ProductCategoryViewSet, basename="catalog-product-category")
router.register("materials", MaterialViewSet, basename="catalog-material")
router.register("products", ProductViewSet, basename="catalog-product")
router.register("third-parties", ThirdPartyViewSet, basename="catalog-third-party")

alternate_detail = AlternateCodeViewSet.as_view({"get": "retrieve", "patch": "partial_update"})
alternate_deactivate = AlternateCodeViewSet.as_view({"post": "deactivate"})
alternate_history = AlternateCodeViewSet.as_view({"get": "history"})

urlpatterns = [
    path("dimensions/", DimensionView.as_view(), name="catalog-dimensions"),
    path("search/", SearchView.as_view(), name="catalog-search"),
    path("alternate-codes/<str:pk>/", alternate_detail, name="catalog-alternate-code-detail"),
    path(
        "alternate-codes/<str:pk>/deactivate/",
        alternate_deactivate,
        name="catalog-alternate-code-deactivate",
    ),
    path(
        "alternate-codes/<str:pk>/history/",
        alternate_history,
        name="catalog-alternate-code-history",
    ),
    path(
        "imports/validate/",
        import_views.ImportValidateView.as_view(),
        name="catalog-import-validate",
    ),
    path(
        "imports/<str:pk>/", import_views.ImportDetailView.as_view(), name="catalog-import-detail"
    ),
    path(
        "imports/<str:pk>/rows/", import_views.ImportRowsView.as_view(), name="catalog-import-rows"
    ),
    path(
        "imports/<str:pk>/execute/",
        import_views.ImportExecuteView.as_view(),
        name="catalog-import-execute",
    ),
    path(
        "imports/<str:pk>/errors.csv",
        import_views.ImportErrorsCsvView.as_view(),
        name="catalog-import-errors",
    ),
    *router.urls,
]
