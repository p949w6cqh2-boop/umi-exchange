"""
Erase one account when its owner asks (the privacy page, "If you ask us to erase you").

  python manage.py erase_account --user <uuid>             # says what it would do, changes nothing
  python manage.py erase_account --user <uuid> --confirm   # erases; it cannot be undone

It takes the account's id, not a username, so the name never lands in a shell history. Erasure is
complete once every backup taken before it has aged out (docs/privacy-retention.md).
"""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.erasure import AccountErasureRefusedError, erase_account, plan
from apps.accounts.models import User
from apps.common.ids import parse_uuid


class Command(BaseCommand):
    help = "Erase one account: its name, contact details and everything it wrote."

    def add_arguments(self, parser):
        parser.add_argument("--user", required=True, metavar="UUID")
        parser.add_argument("--confirm", action="store_true", help="Really erase. Without it, only the plan is shown.")

    def handle(self, *args, **opts):
        pk = parse_uuid(opts["user"])
        user = User.objects.filter(pk=pk).first() if pk else None
        if user is None:
            raise CommandError("No account has that id.")
        try:
            counts = erase_account(user) if opts["confirm"] else plan(user)
        except AccountErasureRefusedError as exc:
            raise CommandError(str(exc)) from exc
        summary = ", ".join(f"{n} {what}" for what, n in counts.items())
        if opts["confirm"]:
            self.stdout.write(self.style.SUCCESS(f"{user.pk}: erased ({summary})."))
        else:
            self.stdout.write(f"{user.pk}: would erase {summary}. Nothing has been erased. Add --confirm to do it.")
