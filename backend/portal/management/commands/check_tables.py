from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

DRAFT = "portal_check_tables"
# Columns, then rules, then indexes, each as (table, description).
PARTS = """
    SELECT c.relname, a.attname || ' ' || format_type(a.atttypid, a.atttypmod) || ' ' || a.attnotnull
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
    WHERE c.relnamespace = %(schema)s::regnamespace AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT c.relname, r.conname || ' ' || pg_get_constraintdef(r.oid)
    FROM pg_constraint r JOIN pg_class c ON c.oid = r.conrelid
    WHERE c.relnamespace = %(schema)s::regnamespace AND r.contype <> 'n'
    UNION ALL
    SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = %(schema)s
"""


class Command(BaseCommand):
    help = (
        "Stop when the tables of the portal are not the ones this version needs. While the portal is in "
        "development its one migration is made anew, so `migrate` leaves an older database as it is."
    )

    def handle(self, *args, **options):
        models = list(apps.get_app_config("portal").get_models(include_auto_created=True))
        with transaction.atomic(), connection.cursor() as cursor:
            # Make the tables once more beside the real ones, compare, and leave nothing behind.
            cursor.execute(f"CREATE SCHEMA {DRAFT}")
            cursor.execute(f"SET LOCAL search_path = {DRAFT}, public")
            with connection.schema_editor(atomic=False) as editor:
                for model in models:
                    if not model._meta.auto_created:  # the others come with the model that has them
                        editor.create_model(model)
            wanted, found = self.parts(cursor, DRAFT), self.parts(cursor, "public")
            transaction.set_rollback(True)
        names = {model._meta.db_table for model in models}
        different = sorted({table for table, _ in wanted ^ found if table in names})
        if different:
            raise CommandError(
                "The database was made by another version of the portal, and this version cannot use it. "
                "Nothing was changed. See “A database from another version” in docs/OPERATIONS.md. "
                f"Tables that differ: {', '.join(different)}."
            )
        self.stdout.write("The tables fit this version.")

    def parts(self, cursor, schema):
        cursor.execute(PARTS, {"schema": schema})
        return {
            (table, text.replace(f"{DRAFT}.", "").replace("public.", "")) for table, text in cursor.fetchall()
        }
