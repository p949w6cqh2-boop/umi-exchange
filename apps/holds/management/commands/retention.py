"""What the board would erase by itself now, and since when each of it was due (docs/privacy-retention.md).

  python manage.py retention            look, and erase nothing
  python manage.py retention --apply    erase it, late or not

The daily sweeps stop when something is more than a week late (apps/holds/late.py). This is how they go on again.
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.formats import date_format

from apps.casework.tasks import cases_due, shred_aged_cases
from apps.holds.late import waiting
from apps.holds.services import everything_held
from apps.needs.tasks import names_due, shred_aged_need_pii


class Command(BaseCommand):
    help = "Say what is due to be erased and since when. Erases nothing without --apply."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="erase it, once you have looked")

    def handle(self, *args, **options):
        if options["apply"]:
            for sweep in (shred_aged_need_pii, shred_aged_cases):
                self.stdout.write(sweep(looked=True))
            return
        found = [words for _, _, words in waiting(*names_due(), *cases_due())]
        if not found:
            self.stdout.write("Nothing is due.")
            return
        for words in found:
            self.stdout.write(f"  {words}")
        if everything_held():
            self.stdout.write("Nothing was erased, and nothing will be: a legal hold on everything is in force.")
            return
        clock = date_format(timezone.localtime(), r"M j, Y \a\t g:i A")
        self.stdout.write(f"Nothing was erased. The server's clock says {clock}. If that is right, and these are too:")
        self.stdout.write("  python manage.py retention --apply")
