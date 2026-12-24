from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AuditConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.audit"
    verbose_name = "Audit"

    def ready(self):
        from .database_log import leave_people_out

        post_migrate.connect(leave_people_out, sender=self, dispatch_uid="audit.database_log")
