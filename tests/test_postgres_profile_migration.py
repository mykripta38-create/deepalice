"""Real PostgreSQL migration coverage; runs only against a dedicated CI test database."""
import os
import unittest

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url


POSTGRES_URL = os.getenv("TEST_POSTGRES_URL")


@unittest.skipUnless(POSTGRES_URL, "TEST_POSTGRES_URL is set only in CI")
class PostgresProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        url = make_url(POSTGRES_URL)
        if url.database != "deepalice_test":
            self.fail("Refusing to run destructive migration tests outside deepalice_test")
        self.engine = sa.create_engine(POSTGRES_URL)
        self.config = Config()
        self.config.set_main_option("script_location", "migrations")
        self.config.set_main_option("sqlalchemy.url", POSTGRES_URL.replace("%", "%%"))
        # The CI database is disposable and dedicated to this test.
        command.downgrade(self.config, "base")
        command.upgrade(self.config, "0001")

    def tearDown(self):
        self.engine.dispose()

    def test_upgrade_downgrade_and_upgrade_preserve_profile_rows(self):
        with self.engine.begin() as conn:
            conn.execute(sa.text("""
                INSERT INTO family_members (id, slot, name, role, settings)
                VALUES (3, 'child', 'Ребёнок', 'child', '{}'::json)
            """))
            conn.execute(sa.text("""
                INSERT INTO memories (scope, member_id, text, text_norm)
                VALUES ('personal', 3, 'старый факт', 'старый факт')
            """))
            conn.execute(sa.text("""
                INSERT INTO conversations (session_id, device_key, member_id)
                VALUES ('legacy-session', 'station-test', 3)
            """))

        command.upgrade(self.config, "head")
        with self.engine.begin() as conn:
            child1 = conn.execute(sa.text(
                "SELECT id, name FROM family_members WHERE slot='child1'"
            )).one()
            child2 = conn.execute(sa.text(
                "SELECT id, name FROM family_members WHERE slot='child2'"
            )).one()
            self.assertEqual((child1.id, child1.name), (3, "Вика"))
            self.assertEqual(child2.name, "Саша")
            self.assertEqual(conn.execute(sa.text(
                "SELECT member_id FROM memories WHERE text='старый факт'"
            )).scalar_one(), 3)
            self.assertEqual(conn.execute(sa.text(
                "SELECT member_id FROM conversations WHERE session_id='legacy-session'"
            )).scalar_one(), 3)

            with self.assertRaises(sa.exc.IntegrityError):
                with conn.begin_nested():
                    conn.execute(sa.text("""
                        INSERT INTO memories (scope, member_id, text, text_norm)
                        VALUES ('personal', 999999, 'orphan', 'orphan')
                    """))

        command.downgrade(self.config, "0001")
        with self.engine.begin() as conn:
            legacy = conn.execute(sa.text(
                "SELECT id, name FROM family_members WHERE slot='child'"
            )).one()
            self.assertEqual((legacy.id, legacy.name), (3, "Ребёнок"))
            self.assertIsNotNone(conn.execute(sa.text(
                "SELECT id FROM family_members WHERE slot='child2'"
            )).scalar_one_or_none())
            self.assertEqual(conn.execute(sa.text(
                "SELECT member_id FROM memories WHERE text='старый факт'"
            )).scalar_one(), 3)

        command.upgrade(self.config, "head")
        with self.engine.connect() as conn:
            self.assertIsNotNone(conn.execute(sa.text(
                "SELECT id FROM family_members WHERE slot='child1'"
            )).scalar_one_or_none())
            self.assertIsNotNone(conn.execute(sa.text(
                "SELECT id FROM family_members WHERE slot='child2'"
            )).scalar_one_or_none())


if __name__ == "__main__":
    unittest.main()
