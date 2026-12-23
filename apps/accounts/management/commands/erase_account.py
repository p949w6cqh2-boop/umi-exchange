"""
Erase one account when its owner asks (the privacy page, "If you ask us to erase you").

  python manage.py erase_account --user <uuid>             # says what it would do, changes nothing
  python manage.py erase_account --user <uuid> --confirm --no-case-record
  python manage.py erase_account --user <uuid> --confirm --person <uuid>   # and their case record

--confirm cannot be undone. The app cannot tell whose case record is whose, so look in casework
first and say which it is. It takes the account's id, not a username, so the name never lands in
a shell history; the plan prints the name, so check it. Erasure is complete once every backup
taken before it has aged out (docs/privacy-retention.md).
"""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.erasure import AccountErasureRefusedError, erase_account, plan, possible_case_records
from apps.accounts.models import User
from apps.common.ids import parse_uuid
from apps.communities.models import Member
from apps.people.models import Person


class Command(BaseCommand):
    help = "Erase one account: its name, contact details and everything it wrote."

    def add_arguments(self, parser):
        parser.add_argument("--user", required=True, metavar="UUID")
        record = parser.add_mutually_exclusive_group()
        record.add_argument("--person", metavar="UUID", help="The case record about them, erased too.")
        record.add_argument("--no-case-record", action="store_true", help="You looked, and there is none.")
        parser.add_argument("--confirm", action="store_true", help="Really erase. Without it, only the plan is shown.")

    def handle(self, *args, **opts):
        pk = parse_uuid(opts["user"])
        user = User.objects.filter(pk=pk).first() if pk else None
        if user is None:
            raise CommandError("No account has that id.")
        person = None
        if opts["person"]:
            pk = parse_uuid(opts["person"])
            person = Person.objects.filter(pk=pk).first() if pk else None
            if person is None:
                raise CommandError("No case record has that id.")
        # Read before the erasure takes the name: the steward checks they pasted the right id.
        places = ", ".join(Member.objects.filter(user=user).values_list("community__name", flat=True)) or "no community"
        who = f"{user.username} ({places}; joined {user.date_joined:%Y-%m-%d})"
        try:
            if opts["confirm"]:
                counts = erase_account(user, person=person, no_case_record=opts["no_case_record"])
            else:
                counts = plan(user, person=person)
        except AccountErasureRefusedError as exc:
            raise CommandError(str(exc)) from exc
        cases = counts.pop("case_records")
        summary = ", ".join(f"{n} {what}" for what, n in counts.items())
        summary += f", {cases} case record" + ("" if cases == 1 else "s")
        if opts["confirm"]:
            self.stdout.write(self.style.SUCCESS(f"{user.pk}: erased ({summary})."))
        else:
            self.stdout.write(f"This is {who}.")
            self.stdout.write(f"{user.pk}: would erase {summary}. Nothing has been erased.")
            total, matches = possible_case_records(user)
            self.stdout.write(f"{total} case record{'' if total == 1 else 's'} exist{'s' if total == 1 else ''} here.")
            for record in matches:
                self.stdout.write(f"Same name, so check it: --person {record.pk} ({record.short_code})")
            self.stdout.write(
                "Look for a case record about them, then add --confirm with --person <its id>, or --no-case-record."
            )
