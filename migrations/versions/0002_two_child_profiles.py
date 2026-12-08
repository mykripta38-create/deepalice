"""Split the legacy shared child profile into two independent profiles.

The legacy child member is preserved as child1, including its personal memories
and conversation ownership. child2 is created empty. No memory rows are deleted.
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0002_two_child_profiles"
down_revision = "0001"
branch_labels = None
depends_on = None


def _settings(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = {}
    return dict(value or {})


def _merge_member(source_slot: str, target_slot: str, target_name: str) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, slot, settings FROM family_members "
            "WHERE slot IN (:source, :target)"
        ),
        {"source": source_slot, "target": target_slot},
    ).mappings().all()
    by_slot = {row["slot"]: row for row in rows}
    source = by_slot.get(source_slot)
    target = by_slot.get(target_slot)

    if source is None:
        return

    if target is None:
        bind.execute(
            sa.text(
                "UPDATE family_members SET slot=:target, name=:name WHERE id=:id"
            ),
            {"target": target_slot, "name": target_name, "id": source["id"]},
        )
        return

    # Defensive collision handling: preserve both profiles' memory/history rows.
    merged = _settings(source["settings"])
    target_settings = _settings(target["settings"])
    merged.update(target_settings)
    disabled = set(_settings(source["settings"]).get("memory_disabled", []))
    disabled.update(target_settings.get("memory_disabled", []))
    if disabled:
        merged["memory_disabled"] = sorted(disabled)

    bind.execute(
        sa.text(
            "UPDATE family_members SET settings=CAST(:settings AS JSON) WHERE id=:id"
        ),
        {"settings": json.dumps(merged), "id": target["id"]},
    )
    bind.execute(
        sa.text("UPDATE memories SET member_id=:target WHERE member_id=:source"),
        {"target": target["id"], "source": source["id"]},
    )
    bind.execute(
        sa.text("UPDATE conversations SET member_id=:target WHERE member_id=:source"),
        {"target": target["id"], "source": source["id"]},
    )
    bind.execute(
        sa.text("DELETE FROM family_members WHERE id=:id"),
        {"id": source["id"]},
    )


def _ensure_child2() -> None:
    op.get_bind().execute(
        sa.text(
            "INSERT INTO family_members (slot, name, role, settings) "
            "SELECT 'child2', 'Ребёнок 2', 'child', CAST('{}' AS JSON) "
            "WHERE NOT EXISTS (SELECT 1 FROM family_members WHERE slot='child2')"
        )
    )


def upgrade() -> None:
    # Keep the old child's ID so existing personal-memory foreign keys stay valid.
    _merge_member("child", "child1", "Ребёнок 1")
    _ensure_child2()


def downgrade() -> None:
    # Restore the legacy slot for old application versions. child2 and its data
    # are deliberately retained rather than deleted, so rollback cannot destroy it.
    _merge_member("child1", "child", "Ребёнок")
