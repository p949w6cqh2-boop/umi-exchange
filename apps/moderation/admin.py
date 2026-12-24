from django.contrib import admin

from .models import Flag


@admin.register(Flag)
class FlagAdmin(admin.ModelAdmin):
    list_display = ("community", "target_type", "reason", "status", "created_at", "resolved_by")
    list_filter = ("status", "reason", "target_type")
    readonly_fields = ("id", "about", "kept", "created_at")

    def get_queryset(self, request):
        """Nobody comes across a report about themself here either (FlagQuerySet.readable_by)."""
        return super().get_queryset(request).exclude(about__user=request.user)

    def changelist_view(self, request, extra_context=None):
        # Said whether or not there is one, so it never gives one away.
        left_out = {"subtitle": "Any report about you is left out here."}
        return super().changelist_view(request, {**left_out, **(extra_context or {})})
