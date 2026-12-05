from portal.admin import site
from django.urls import path
from portal import api

urlpatterns = [
    path("admin/", site.urls),
    path("api/<path:route>", api.dispatch),
    path("api/", api.dispatch),
]
