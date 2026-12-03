"""workflow board stages, work item types, 10 m cell grids, photo evidence, crop profile

- alert statuses move to the board stages: acknowledged -> in_review, assigned/field_visit -> in_field,
  resolved -> closed
- alert gets item_type (crop | enrol | dq), area_name (village-level items), approval, staleness, escalation
- farm_cell_grid stores per-cell index values for intra-plot maps
- media stores geo-tagged photo evidence; field_validation records geofence distance
- crop.profile holds crop facts for data checks (e.g. plausible plant density)

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

OPEN = "status in ('new','in_review','approved','in_field','verified')"


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.add_column("crop", sa.Column("profile", postgresql.JSONB, nullable=False, server_default="{}"))
    op.execute("""update crop set profile = '{"density_per_ha": [370, 2700], "yield_qtl_per_ha": 20}'
                  where code = 'arecanut'""")

    op.add_column("alert", sa.Column("item_type", sa.String(10), nullable=False, server_default="crop"))
    op.add_column("alert", sa.Column("area_name", sa.String(160), nullable=True))
    op.add_column("alert", sa.Column("requires_approval", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("alert", sa.Column("data_age_days", sa.Integer, nullable=True))
    op.add_column("alert", sa.Column("stale", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("alert", sa.Column("escalation_level", sa.Integer, nullable=False, server_default="0"))
    op.alter_column("alert", "farm_id", nullable=True)
    op.create_check_constraint("ck_alert_item_type", "alert", "item_type in ('crop','enrol','dq')")
    op.execute("update alert set item_type = 'dq' where category = 'data_quality'")
    op.drop_index("uq_alert_open_per_farm_rule", table_name="alert")
    op.execute("""update alert set status = case status
                    when 'acknowledged' then 'in_review' when 'assigned' then 'in_field'
                    when 'field_visit' then 'in_field' when 'resolved' then 'closed' else status end""")
    op.execute("""update alert_event set to_status = case to_status
                    when 'acknowledged' then 'in_review' when 'assigned' then 'in_field'
                    when 'field_visit' then 'in_field' when 'resolved' then 'closed' else to_status end,
                  from_status = case from_status
                    when 'acknowledged' then 'in_review' when 'assigned' then 'in_field'
                    when 'field_visit' then 'in_field' when 'resolved' then 'closed' else from_status end""")
    op.execute("update alert set requires_approval = (priority = 'high' or confidence <> 'high')")
    op.create_index("uq_alert_open_per_farm_rule", "alert", ["farm_id", "programme_code", "rule_code"], unique=True,
                    postgresql_where=sa.text(OPEN))

    op.add_column("field_validation", sa.Column("distance_m", sa.Float, nullable=True))
    op.add_column("field_validation", sa.Column("geofence_ok", sa.Boolean, nullable=True))

    op.create_table(
        "farm_cell_grid",
        sa.Column("observation_id", sa.BigInteger, sa.ForeignKey("farm_observation.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("farm_id", sa.Integer, nullable=False),
        sa.Column("obs_date", sa.Date, nullable=False),
        sa.Column("crs", sa.String(20), nullable=False),
        sa.Column("res_m", sa.Float, nullable=False),
        sa.Column("cells", postgresql.JSONB, nullable=False),
        sa.Column("values", postgresql.JSONB, nullable=False),
    )
    op.create_index("ix_farm_cell_grid_farm_id", "farm_cell_grid", ["farm_id"])
    op.create_table(
        "media",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("content_type", sa.String(40), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("path", sa.Text, nullable=False),
        sa.Column("uploaded_by", sa.Integer, sa.ForeignKey("app_user.id"), nullable=True),
        sa.Column("alert_id", sa.Integer, sa.ForeignKey("alert.id", ondelete="SET NULL"), nullable=True),
        sa.Column("lon", sa.Float, nullable=True),
        sa.Column("lat", sa.Float, nullable=True),
        sa.Column("created_at", ts, server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    raise NotImplementedError("0004 remaps alert statuses; restore from backup to go back")
