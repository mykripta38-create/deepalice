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

members = sa.table(
    "family_members",
    sa.column("id", sa.Integer),
    sa.column("slot", sa.String),
    sa.column("name", sa.String),
    sa.column("role", sa.String),
    sa.column("settings", sa.JSON),
)
memories = sa.table("memories", sa.column("member_id", sa.Integer))
conversations = sa.table("conversations", sa.column("member_id", sa.Integer))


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
        sa.select(members.c.id, members.c.slot, members.c.settings).where(
            members.c.slot.in_((source_slot, target_slot))
        )
    ).mappings().all()
    by_slot = {row["slot"]: row for row in rows}
    source, target = by_slot.get(source_slot), by_slot.get(target_slot)
    if source is None:
        # Also correct the display name on an already migrated slot.
        if target is not None:
            bind.execute(sa.update(members).where(members.c.id == target["id"]).values(name=target_name))
        return
    if target is None:
        bind.execute(
            sa.update(members).where(members.c.id == source["id"])
            .values(slot=target_slot, name=target_name)
        )
        return

    # Defensive collision handling: preserve both profiles' memory/history rows.
    source_settings, target_settings = _settings(source["settings"]), _settings(target["settings"])
    merged = dict(source_settings)
    merged.update(target_settings)
    disabled = set(source_settings.get("memory_disabled", []))
    disabled.update(target_settings.get("memory_disabled", []))
    if disabled:
        merged["memory_disabled"] = sorted(disabled)
    bind.execute(
        sa.update(members).where(members.c.id == target["id"])
        .values(name=target_name, settings=merged)
    )
    bind.execute(sa.update(memories).where(memories.c.member_id == source["id"]).values(member_id=target["id"]))
    bind.execute(sa.update(conversations).where(conversations.c.member_id == source["id"]).values(member_id=target["id"]))
    bind.execute(sa.delete(members).where(members.c.id == source["id"]))


def _ensure_child2() -> None:
    bind = op.get_bind()
    exists = bind.execute(sa.select(members.c.id).where(members.c.slot == "child2")).first()
    if exists is None:
        bind.execute(sa.insert(members).values(slot="child2", name="Саша", role="child", settings={}))
    else:
        bind.execute(sa.update(members).where(members.c.slot == "child2").values(name="Саша"))


def upgrade() -> None:
    # Keep the old child's ID so existing personal-memory foreign keys stay valid.
    _merge_member("child", "child1", "Вика")
    _ensure_child2()


def downgrade() -> None:
    # Restore the legacy slot for old application versions. child2 and its data
    # are deliberately retained rather than deleted, so rollback cannot destroy it.
    _merge_member("child1", "child", "Ребёнок")
