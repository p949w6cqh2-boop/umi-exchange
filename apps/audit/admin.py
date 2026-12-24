"""Audit admin — read-only. No create/edit/delete."""

from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["timestamp", "user", "action", "resource_type", "resource_id"]
    list_filter = ["action", "resource_type"]
    search_fields = ["resource_id", "user__username"]
    readonly_fields = ["id", "user", "action", "resource_type", "resource_id", "details", "ip_hash", "timestamp"]
    ordering = ["-timestamp"]

    def get_queryset(self, request):
        """Every row but those of a report or a block about whoever is looking. Both name who made it, and
        that person was told this one would not be shown it (founder's key 598; "they aren't told")."""
        from apps.communities.models import Member
        from apps.moderation.models import Flag

        reports = Flag.objects.filter(about__user=request.user).values("pk")
        me = Member.objects.filter(user=request.user).values("pk")
        return (
            super()
            .get_queryset(request)
            .exclude(resource_id__in=reports)
            .exclude(action__in=("member.blocked", "member.unblocked"), resource_id__in=me)
        )

    def changelist_view(self, request, extra_context=None):
        # Said whether or not there is one, so it never gives one away.
        left_out = {"subtitle": "Any report or block about you is left out here."}
        return super().changelist_view(request, {**left_out, **(extra_context or {})})

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
