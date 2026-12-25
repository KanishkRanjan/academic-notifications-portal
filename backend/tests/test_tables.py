"""The start of the portal stops when the database was made by another version."""

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase


class TableTests(TestCase):
    def check(self):
        call_command("check_tables", verbosity=0)

    def test_the_tables_of_the_migration_are_the_ones_the_models_need(self):
        self.check()
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_namespace WHERE nspname = 'portal_check_tables'")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SHOW search_path")
            self.assertNotIn("portal_check", cursor.fetchone()[0])

    def test_an_older_database_stops_it_and_migrate_does_not_notice(self):
        for change, table in (
            ("DROP TABLE portal_formergoogleidentity", "portal_formergoogleidentity"),
            ("ALTER TABLE portal_poll DROP COLUMN operation", "portal_poll"),
            ("ALTER TABLE portal_batch ALTER COLUMN name TYPE varchar(7)", "portal_batch"),
            (
                "ALTER TABLE portal_meetaccount DROP CONSTRAINT portal_meetaccount_subject_key",
                "portal_meetaccount",
            ),
            ("DROP INDEX unsent_delivery", "portal_outbox"),
        ):
            with self.subTest(change), connection.cursor() as cursor:
                cursor.execute("SAVEPOINT older")
                cursor.execute(change)
                call_command("migrate", verbosity=0, interactive=False)
                with self.assertRaisesRegex(CommandError, f"Tables that differ: {table}[.]$"):
                    self.check()
                cursor.execute("ROLLBACK TO SAVEPOINT older")
