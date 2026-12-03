"""one observation per farm, date and collection

Overlapping Sentinel-2 tiles of the same pass produced two observations for a farm on one date.
Keep the one with the most clear pixels, then enforce uniqueness.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        delete from farm_observation o
        using (
            select id, row_number() over (partition by farm_id, obs_date, collection
                                          order by valid_pixels desc, id) as rn
            from farm_observation
        ) d
        where o.id = d.id and d.rn > 1
    """)
    op.create_unique_constraint("uq_obs_farm_date_collection", "farm_observation",
                                ["farm_id", "obs_date", "collection"])


def downgrade() -> None:
    op.drop_constraint("uq_obs_farm_date_collection", "farm_observation", type_="unique")
