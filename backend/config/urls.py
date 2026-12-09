from portal.admin import site
from django.urls import path
from portal import api, offline_policies
from .health import readiness

urlpatterns = [
    path("api/health", readiness),
    path("api/public/offline-policies", offline_policies.catalogue),
    path("admin/", site.urls),
    path("api/<path:route>", api.dispatch),
    path("api/", api.dispatch),
]
