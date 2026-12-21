"""
Paddock Solutions — Accounts Payable URLs
"""
from rest_framework.routers import DefaultRouter

from .views import PayableCategoryViewSet, PayableDocumentViewSet, SupplierViewSet

router = DefaultRouter()
router.register("suppliers", SupplierViewSet, basename="supplier")
router.register("categories", PayableCategoryViewSet, basename="payable-category")
router.register("documents", PayableDocumentViewSet, basename="payable-document")

urlpatterns = router.urls
