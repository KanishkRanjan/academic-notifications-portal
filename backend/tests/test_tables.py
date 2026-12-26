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

    def test_the_tables_still_fit_after_a_backup_is_restored(self):
        """A restore makes every index and rule anew from PostgreSQL's own words for it."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename LIKE 'portal%%' AND indexdef LIKE '%% WHERE %%'"
            )
            for name, words in cursor.fetchall():
                cursor.execute(f'DROP INDEX "{name}"')
                cursor.execute(words)
            cursor.execute(
                "SELECT c.relname, r.conname, pg_get_constraintdef(r.oid) FROM pg_constraint r "
                "JOIN pg_class c ON c.oid = r.conrelid "
                "WHERE r.contype = 'c' AND c.relnamespace = 'public'::regnamespace AND c.relname LIKE 'portal%%'"
            )
            for table, name, words in cursor.fetchall():
                cursor.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"')
                cursor.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" {words}')
        self.check()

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
