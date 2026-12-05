from django.contrib import admin
from django.apps import apps
from django.contrib.auth.models import User, Group


class ReadOnlyAdmin(admin.ModelAdmin):
    """Operational inspection only. Domain mutations go through secured services."""

    def has_module_permission(self, request):
        from .access import is_owner

        return is_owner(request.user)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


for model in apps.get_app_config("portal").get_models():
    admin.site.register(model, ReadOnlyAdmin)
# Django's stock user/group editors bypass scoped delegation. Keep them unavailable.
admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.site_header = "Campus / Data inspector"
