from django.contrib import admin
from django.apps import apps
from django.http import HttpResponseRedirect
from .access import is_owner
from .models import AccountSecurity, AnonymousAnswer, Phone


class PortalAdminSite(admin.AdminSite):
    site_header = "Campus / Data inspector"

    def has_permission(self, request):
        return (
            super().has_permission(request)
            and is_owner(request.user)
            and not AccountSecurity.objects.filter(user=request.user, must_change_password=True).exists()
        )

    def login(self, request, extra_context=None):
        """People sign in and choose passwords on the portal's own pages, which limit wrong guesses."""
        return HttpResponseRedirect("/")

    password_change = login


class ReadOnlyAdmin(admin.ModelAdmin):
    """Operational inspection only. Domain mutations go through secured services."""

    def has_module_permission(self, request):
        return is_owner(request.user)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


site = PortalAdminSite(name="admin")
# User/group editors are intentionally absent from this site's registry.
for model in apps.get_app_config("portal").get_models():
    if model is AnonymousAnswer:
        continue  # Next to the list of who took part, a new row would show what the newest voter chose.
    # A phone's address and keys would let the reader send notifications to it.
    private = {"exclude": ("endpoint", "p256dh", "auth")} if model is Phone else {}
    site.register(model, ReadOnlyAdmin, **private)
