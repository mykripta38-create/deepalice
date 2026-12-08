import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "0002_two_child_profiles.py"
)
SPEC = importlib.util.spec_from_file_location("two_child_profiles_migration", MIGRATION_PATH)
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


class TwoChildProfileMigrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = sa.create_engine("sqlite://")
        @sa.event.listens_for(self.engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
        metadata = sa.MetaData()
        self.members = sa.Table(
            "family_members", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("slot", sa.String(20), nullable=False, unique=True),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("role", sa.String(20), nullable=False),
            sa.Column("settings", sa.JSON, nullable=False),
        )
        self.memories = sa.Table(
            "memories", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("member_id", sa.Integer, sa.ForeignKey("family_members.id", ondelete="CASCADE")),
            sa.Column("scope", sa.String(10), nullable=False),
            sa.Column("text", sa.String(500), nullable=False),
        )
        self.conversations = sa.Table(
            "conversations", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("member_id", sa.Integer, sa.ForeignKey("family_members.id", ondelete="SET NULL")),
        )
        metadata.create_all(self.engine)

    def tearDown(self):
        self.engine.dispose()

    def test_legacy_child_is_renamed_without_losing_memory_or_history(self):
        with self.engine.begin() as conn:
            conn.execute(self.members.insert(), [
                {"id": 1, "slot": "adult1", "name": "Взрослый 1", "role": "adult", "settings": {}},
                {"id": 3, "slot": "child", "name": "Ребёнок", "role": "child", "settings": {"memory_disabled": ["family"]}},
            ])
            conn.execute(self.memories.insert(), [
                {"id": 10, "member_id": 3, "scope": "personal", "text": "старый детский факт"},
                {"id": 11, "member_id": None, "scope": "family", "text": "общий семейный факт"},
            ])
            conn.execute(self.conversations.insert(), [{"id": 20, "member_id": 3}])

            with patch.object(MIGRATION.op, "get_bind", return_value=conn):
                MIGRATION.upgrade()

            child1 = conn.execute(
                sa.select(self.members).where(self.members.c.slot == "child1")
            ).mappings().one()
            child2 = conn.execute(
                sa.select(self.members).where(self.members.c.slot == "child2")
            ).mappings().one()
            personal = conn.execute(
                sa.select(self.memories).where(self.memories.c.id == 10)
            ).mappings().one()
            family = conn.execute(
                sa.select(self.memories).where(self.memories.c.id == 11)
            ).mappings().one()
            conversation = conn.execute(
                sa.select(self.conversations).where(self.conversations.c.id == 20)
            ).mappings().one()

            self.assertEqual(child1["id"], 3)
            self.assertEqual(child1["name"], "Вика")
            self.assertEqual(child1["settings"]["memory_disabled"], ["family"])
            self.assertEqual(child2["role"], "child")
            self.assertEqual(personal["member_id"], 3)
            self.assertIsNone(family["member_id"])
            self.assertEqual(conversation["member_id"], 3)
            self.assertIsNone(conn.execute(
                sa.select(self.members.c.id).where(self.members.c.slot == "child")
            ).first())

    def test_existing_child1_and_legacy_child_are_merged_without_deleting_facts(self):
        with self.engine.begin() as conn:
            conn.execute(self.members.insert(), [
                {"id": 3, "slot": "child", "name": "Старый ребёнок", "role": "child", "settings": {"memory_disabled": ["family"]}},
                {"id": 7, "slot": "child1", "name": "Вика", "role": "child", "settings": {"memory_disabled": ["personal"]}},
            ])
            conn.execute(self.memories.insert(), [
                {"id": 10, "member_id": 3, "scope": "personal", "text": "факт из старого профиля"},
                {"id": 12, "member_id": 7, "scope": "personal", "text": "факт из нового профиля"},
            ])
            with patch.object(MIGRATION.op, "get_bind", return_value=conn):
                MIGRATION.upgrade()

            child1 = conn.execute(
                sa.select(self.members).where(self.members.c.slot == "child1")
            ).mappings().one()
            facts = conn.execute(
                sa.select(self.memories.c.member_id).order_by(self.memories.c.id)
            ).all()
            self.assertEqual(child1["id"], 7)
            self.assertEqual(set(child1["settings"]["memory_disabled"]), {"family", "personal"})
            self.assertEqual(facts, [(7,), (7,)])
            self.assertEqual(conn.execute(sa.select(sa.func.count()).select_from(self.members)).scalar_one(), 2)


    def test_downgrade_keeps_second_child_and_all_foreign_key_rows(self):
        with self.engine.begin() as conn:
            conn.execute(self.members.insert(), [
                {"id": 3, "slot": "child1", "name": "Вика", "role": "child", "settings": {}},
                {"id": 4, "slot": "child2", "name": "Саша", "role": "child", "settings": {}},
            ])
            conn.execute(self.memories.insert(), [
                {"id": 30, "member_id": 3, "scope": "personal", "text": "факт Вики"},
                {"id": 40, "member_id": 4, "scope": "personal", "text": "факт Саши"},
            ])
            conn.execute(self.conversations.insert(), [
                {"id": 50, "member_id": 3},
                {"id": 60, "member_id": 4},
            ])

            with patch.object(MIGRATION.op, "get_bind", return_value=conn):
                MIGRATION.downgrade()

            legacy = conn.execute(
                sa.select(self.members).where(self.members.c.slot == "child")
            ).mappings().one()
            child2 = conn.execute(
                sa.select(self.members).where(self.members.c.slot == "child2")
            ).mappings().one()
            self.assertEqual(legacy["id"], 3)
            self.assertEqual(legacy["name"], "Ребёнок")
            self.assertEqual(child2["id"], 4)
            self.assertEqual(
                conn.execute(sa.select(self.memories.c.member_id).order_by(self.memories.c.id)).all(),
                [(3,), (4,)],
            )
            self.assertEqual(
                conn.execute(sa.select(self.conversations.c.member_id).order_by(self.conversations.c.id)).all(),
                [(3,), (4,)],
            )

            with patch.object(MIGRATION.op, "get_bind", return_value=conn):
                MIGRATION.upgrade()
            self.assertIsNotNone(conn.execute(
                sa.select(self.members.c.id).where(self.members.c.slot == "child1")
            ).first())
            self.assertIsNotNone(conn.execute(
                sa.select(self.members.c.id).where(self.members.c.slot == "child2")
            ).first())


if __name__ == "__main__":
    unittest.main()
