"""data pulls: a pull record per imagery request, search chunks and process jobs linked to it, ingest watermarks

- data_pull: who asked for what (sensor, region, window, reason, options), status, progress summary
- job.pull_id and scene.pull_id: lineage from pull to search chunk, scene and process job
- ingest_watermark: archive searched without a gap up to this date, per sensor and region
- existing watermarks are seeded from scenes already held, so catch-up pulls start in the right place

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "data_pull",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("collection", sa.String(40), nullable=False),
        sa.Column("region_code", sa.String(40)),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("options", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("chunks_total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("summary", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("requested_by", sa.Integer, sa.ForeignKey("app_user.id", ondelete="SET NULL")),
        sa.Column("requested_label", sa.String(160), nullable=False, server_default="system"),
        sa.Column("created_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", ts),
        sa.Column("finished_at", ts),
        sa.CheckConstraint("start_date <= end_date", name="ck_data_pull_window"),
        sa.CheckConstraint("status in ('queued','searching','processing','completed','partial','failed','cancelled')",
                           name="ck_data_pull_status"),
    )
    op.create_index("ix_data_pull_active", "data_pull", ["collection", "status"])
    op.add_column("job", sa.Column("pull_id", sa.BigInteger, sa.ForeignKey("data_pull.id", ondelete="SET NULL")))
    op.create_index("ix_job_pull_id", "job", ["pull_id"])
    op.add_column("scene", sa.Column("pull_id", sa.BigInteger, sa.ForeignKey("data_pull.id", ondelete="SET NULL")))
    op.create_table(
        "ingest_watermark",
        sa.Column("collection", sa.String(40), primary_key=True),
        sa.Column("region_code", sa.String(40), primary_key=True),
        sa.Column("covered_through", sa.Date, nullable=False),
        sa.Column("latest_image_at", ts),
        sa.Column("last_success_at", ts, nullable=False, server_default=sa.func.now()),
        sa.Column("last_pull_id", sa.BigInteger),
    )
    # Seed from what is already held: a region is covered up to its latest scene that touches its farms.
    op.execute("""
        insert into ingest_watermark (collection, region_code, covered_through, latest_image_at)
        select s.collection, f.region_code, max(s.acquired_at)::date, max(s.acquired_at)
        from scene s join farm f on st_intersects(f.monitor_geom, s.footprint)
        group by s.collection, f.region_code
    """)


def downgrade() -> None:
    op.drop_table("ingest_watermark")
    op.drop_column("scene", "pull_id")
    op.drop_index("ix_job_pull_id", table_name="job")
    op.drop_column("job", "pull_id")
    op.drop_index("ix_data_pull_active", table_name="data_pull")
    op.drop_table("data_pull")
