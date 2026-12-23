from portal.admin import site
from django.urls import path
from portal import api
from .health import readiness

urlpatterns = [
    path("api/health", readiness),
    path("admin/", site.urls),
    path("api/<path:route>", api.dispatch),
    path("api/", api.dispatch),
]
