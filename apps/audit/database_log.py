"""PostgreSQL's own log says why it refused a save, and not what was in it.

Left alone it copies the save whole: `Key (email)=(ann@example.org) already exists`, then every value. That
file is outside the site, so config/logs.py never sees it and the rule has to sit with the database. The
site's log still has the traceback.

Set after every migrate (AuditConfig.ready), because a backup doesn't carry it. It holds for each connection
opened from then on. Never as an option in DATABASE_URL: the limited user the site can run as (APP_DB_USER)
may not set these, and PostgreSQL would refuse to let it in at all.
"""

import sys

from django.db import DatabaseError, connections, transaction

RULES = {"log_min_error_statement": "panic", "log_error_verbosity": "terse"}


def leave_people_out(*, using, verbosity=1, stdout=None, **kwargs):
    connection = connections[using]
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        database = connection.ops.quote_name(cursor.fetchone()[0])
        try:
            with transaction.atomic(using=using):
                for name, value in RULES.items():
                    cursor.execute(f"ALTER DATABASE {database} SET {name} = '{value}'")
        except DatabaseError:  # not ours to set, as on a hosted database; whoever runs it may have done it already
            cursor.execute("SELECT name, setting FROM pg_settings WHERE name = ANY(%s)", [list(RULES)])
            if verbosity and dict(cursor.fetchall()) != RULES:
                wanted = " and ".join(f"{name} = {value}" for name, value in RULES.items())
                print(
                    f"The database writes people's details into its own log when it refuses a save, and this user"
                    f" may not stop it. Ask whoever runs the database to set {wanted}.",
                    file=stdout or sys.stdout,
                )
