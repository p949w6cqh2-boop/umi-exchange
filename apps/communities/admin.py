from django.contrib import admin

from .models import Category, Community, Member


@admin.register(Community)
class CommunityAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "join_code", "visibility", "resets_enabled", "is_active", "created_at"]
    prepopulated_fields = {"slug": ("name",)}

    def get_readonly_fields(self, request, obj=None):
        """A reset code opens a whole account, so only a superuser says which communities get them."""
        fields = super().get_readonly_fields(request, obj)
        return fields if request.user.is_superuser else (*fields, "resets_enabled")


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ["display_name", "community", "role", "is_active", "joined_at"]
    list_filter = ["role", "is_active"]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["icon", "name", "community", "sort_order", "is_active"]
