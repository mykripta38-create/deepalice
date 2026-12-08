"""Real PostgreSQL migration coverage; runs only against a dedicated CI test database."""
import asyncio
import os
import unittest

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.models import Conversation, Message
from app.database.repository import Repository
from app.profiles.modes import DEFAULT_MEMBERS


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


    def test_ensure_members_after_migration_is_idempotent(self):
        with self.engine.begin() as conn:
            conn.execute(sa.text("""
                INSERT INTO family_members (slot, name, role, settings)
                VALUES ('child', 'Ребёнок', 'child', '{}'::json)
            """))
        command.upgrade(self.config, "head")

        async_url = POSTGRES_URL
        for prefix in ("postgresql://", "postgres://"):
            if async_url.startswith(prefix):
                async_url = "postgresql+psycopg://" + async_url[len(prefix):]
                break
        async_engine = create_async_engine(async_url)

        async def scenario():
            repo = Repository(async_sessionmaker(async_engine, expire_on_commit=False))
            first = await repo.ensure_members(DEFAULT_MEMBERS)
            second = await repo.ensure_members(DEFAULT_MEMBERS)
            return first, second

        try:
            first, second = asyncio.run(scenario())
        finally:
            asyncio.run(async_engine.dispose())

        self.assertEqual({row["slot"] for row in first}, {row["slot"] for row in second})
        for slot in ("child1", "child2"):
            first_row = next(row for row in first if row["slot"] == slot)
            second_row = next(row for row in second if row["slot"] == slot)
            self.assertEqual(first_row["id"], second_row["id"])
        with self.engine.connect() as conn:
            for slot in ("child1", "child2", "adult1", "adult2", "guest"):
                self.assertEqual(conn.execute(sa.text(
                    "SELECT count(*) FROM family_members WHERE slot=:slot"
                ), {"slot": slot}).scalar_one(), 1)

    def test_archive_save_turn_separates_two_members_in_same_yandex_session(self):
        with self.engine.begin() as conn:
            conn.execute(sa.text("""
                INSERT INTO family_members (slot, name, role, settings)
                VALUES ('child', 'Ребёнок', 'child', '{}'::json)
            """))
        command.upgrade(self.config, "head")
        with self.engine.begin() as conn:
            vika_id = conn.execute(sa.text(
                "SELECT id FROM family_members WHERE slot='child1'"
            )).scalar_one()
            sasha_id = conn.execute(sa.text(
                "SELECT id FROM family_members WHERE slot='child2'"
            )).scalar_one()

        async_url = POSTGRES_URL
        for prefix in ("postgresql://", "postgres://"):
            if async_url.startswith(prefix):
                async_url = "postgresql+psycopg://" + async_url[len(prefix):]
                break
        async_engine = create_async_engine(async_url)

        async def scenario():
            repo = Repository(async_sessionmaker(async_engine, expire_on_commit=False))
            await repo.save_turn("same-yandex-session", "station-1", vika_id, "вопрос Вики", "ответ Вики")
            await repo.save_turn("same-yandex-session", "station-1", sasha_id, "вопрос Саши", "ответ Саши")
            async with async_sessionmaker(async_engine)() as session:
                conversations = (await session.scalars(sa.select(Conversation))).all()
                messages = (await session.scalars(sa.select(Message).order_by(Message.id))).all()
                return conversations, messages

        try:
            conversations, messages = asyncio.run(scenario())
        finally:
            asyncio.run(async_engine.dispose())

        matching = [row for row in conversations if row.device_key == "station-1"]
        self.assertEqual(len(matching), 2)
        self.assertEqual({row.member_id for row in matching}, {vika_id, sasha_id})
        self.assertEqual(len({row.session_id for row in matching}), 2)
        by_content = {message.content: message.conversation_id for message in messages}
        conv_by_member = {row.member_id: row.id for row in matching}
        self.assertEqual(by_content["вопрос Вики"], conv_by_member[vika_id])
        self.assertEqual(by_content["ответ Вики"], conv_by_member[vika_id])
        self.assertEqual(by_content["вопрос Саши"], conv_by_member[sasha_id])
        self.assertEqual(by_content["ответ Саши"], conv_by_member[sasha_id])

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
