from django.contrib import admin
from django.urls import path
from portal import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/<path:route>", api.dispatch),
    path("api/", api.dispatch),
]
