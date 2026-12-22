from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("recipe-types", views.RecipeTypeViewSet, basename="recipes-type")
router.register("recipes", views.RecipeViewSet, basename="recipes-recipe")
router.register("recipe-versions", views.RecipeVersionViewSet, basename="recipes-version")

ATTACHMENT = views.AttachmentViewSet

POLICY = views.RecipePolicyViewSet

urlpatterns = [
    path(
        "recipe-policies/<str:pk>/",
        POLICY.as_view({"get": "retrieve", "patch": "partial_update"}),
    ),
    path("recipe-attachments/<str:pk>/", ATTACHMENT.as_view({"delete": "destroy"})),
    path("recipe-attachments/<str:pk>/download/", ATTACHMENT.as_view({"get": "download"})),
    path(
        "catalog/products/<str:pk>/eligible-recipe-versions/",
        views.EligibleVersionsViewSet.as_view({"get": "eligible"}),
    ),
    *router.urls,
]
