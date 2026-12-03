"""global: regions, crops, crop calendars, programmes, generic admin areas, hectares

Removes the Shivamogga / arecanut assumptions from the schema:
- taluk + village tables -> admin_area hierarchy (any country, local level names) + farm.admin_path
- farm gets region_code, crop_code; acres -> hectares
- rule sets and alerts belong to a programme (regions x crops); one live rule set per programme
- rule JSON: scope.taluks -> scope.areas, adds scope.crops / regions / stages

Existing data (if any) is attached to region 'shivamogga', crop 'arecanut', programme 'areca-shivamogga'.
A fresh install gets empty configuration tables; `madhyast-sat seed` or the API fills them.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

ACRE_HA = 0.40468564224
ARECA_STAGES = """[
  {"name": "monsoon", "start": "06-01", "end": "09-30"},
  {"name": "post_monsoon", "start": "10-01", "end": "10-31"},
  {"name": "dry_season", "start": "11-01", "end": "05-31"},
  {"name": "fertiliser_window_1", "start": "05-01", "end": "06-30"},
  {"name": "fertiliser_window_2", "start": "09-01", "end": "10-31"},
  {"name": "harvest", "start": "11-01", "end": "02-28"}
]"""


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "region",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
        sa.Column("timezone", sa.String(60), nullable=False, server_default="UTC"),
        sa.Column("collections", postgresql.ARRAY(sa.String(40)), nullable=False,
                  server_default="{sentinel-2-l2a}"),
        sa.Column("max_cloud_pct", sa.Float, nullable=False, server_default="80"),
        sa.Column("weather_provider", sa.String(30), nullable=False, server_default="nasa_power"),
        sa.Column("admin_levels", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", ts, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_region_geom", "region", ["geom"], postgresql_using="gist")
    op.create_table(
        "crop",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("scientific_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("crop_type", sa.String(20), nullable=False, server_default="annual"),
        sa.Column("canopy_ndvi_min", sa.Float, nullable=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", ts, server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "crop_calendar",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("crop_code", sa.String(40), sa.ForeignKey("crop.code", ondelete="CASCADE"), nullable=False),
        sa.Column("region_code", sa.String(40), sa.ForeignKey("region.code", ondelete="CASCADE"), nullable=True),
        sa.Column("stages", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("updated_at", ts, server_default=sa.func.now(), nullable=False),
    )
    op.execute("alter table crop_calendar add constraint uq_crop_calendar_crop_region "
               "unique nulls not distinct (crop_code, region_code)")
    op.create_table(
        "programme",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("regions", postgresql.ARRAY(sa.String(40)), nullable=False, server_default="{}"),
        sa.Column("crops", postgresql.ARRAY(sa.String(40)), nullable=False, server_default="{}"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", ts, server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "admin_area",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("level", sa.Integer, nullable=False),
        sa.Column("level_name", sa.String(30), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("admin_area.id"), nullable=True),
    )
    op.execute("alter table admin_area add constraint uq_admin_area "
               "unique nulls not distinct (country, level, name, parent_id)")

    op.add_column("farm", sa.Column("region_code", sa.String(40), sa.ForeignKey("region.code"), nullable=True))
    op.add_column("farm", sa.Column("crop_code", sa.String(40), sa.ForeignKey("crop.code"), nullable=True))
    op.add_column("farm", sa.Column("admin_area_id", sa.Integer, sa.ForeignKey("admin_area.id"), nullable=True))
    op.add_column("farm", sa.Column("admin_path", postgresql.JSONB, nullable=False, server_default="[]"))
    op.add_column("farm", sa.Column("area_ha", sa.Float, nullable=True))
    op.add_column("farm", sa.Column("boundary_area_ha", sa.Float, nullable=True))
    op.add_column("rule_set", sa.Column("programme_code", sa.String(40), sa.ForeignKey("programme.code"),
                                        nullable=True))
    op.add_column("alert", sa.Column("programme_code", sa.String(40), sa.ForeignKey("programme.code"),
                                     nullable=True))

    conn = op.get_bind()
    has_data = conn.execute(sa.text("select exists(select 1 from farm) or exists(select 1 from rule_set)")).scalar()
    if has_data:
        op.execute("""
            insert into region (code, name, country, geom, timezone, collections, admin_levels)
            values ('shivamogga', 'Shivamogga arecanut belt', 'IN',
                    ST_Multi(ST_MakeEnvelope(74.6, 13.4, 75.9, 14.6, 4326)), 'Asia/Kolkata',
                    '{sentinel-2-l2a,sentinel-1-rtc}', '{district,taluk,village}')
        """)
        op.execute("""insert into crop (code, name, scientific_name, crop_type, canopy_ndvi_min, description)
                      values ('arecanut', 'Arecanut', 'Areca catechu', 'perennial', 0.45,
                              'Tall single-stem areca trees, often with pepper or banana intercrops')""")
        op.execute(sa.text("insert into crop_calendar (crop_code, region_code, stages) "
                           "values ('arecanut', 'shivamogga', cast(:s as jsonb))").bindparams(s=ARECA_STAGES))
        op.execute("""insert into programme (code, name, description, regions, crops)
                      values ('areca-shivamogga', 'Arecanut monitoring, Shivamogga',
                              'Madhyast farm-to-market programme', '{shivamogga}', '{arecanut}')""")

        # taluk/village -> admin_area (district > taluk > village)
        op.execute("insert into admin_area (country, level, level_name, name) "
                   "select distinct 'IN', 1, 'district', district from taluk")
        op.execute("""insert into admin_area (country, level, level_name, name, parent_id)
                      select 'IN', 2, 'taluk', t.name, d.id from taluk t
                      join admin_area d on d.level = 1 and d.name = t.district""")
        op.execute("""insert into admin_area (country, level, level_name, name, parent_id)
                      select 'IN', 3, 'village', v.name, at.id from village v
                      join taluk t on t.id = v.taluk_id
                      join admin_area d on d.level = 1 and d.name = t.district
                      join admin_area at on at.level = 2 and at.name = t.name and at.parent_id = d.id""")
        op.execute("""insert into admin_area (country, level, level_name, name)
                      select distinct 'IN', 3, 'village', v.name from village v where v.taluk_id is null""")
        op.execute(f"""update farm set region_code = 'shivamogga', crop_code = 'arecanut',
                              area_ha = area_acres * {ACRE_HA}, boundary_area_ha = boundary_area_acres * {ACRE_HA}""")  # noqa: S608
        op.execute("""update farm f set admin_area_id = av.id
                      from village v join taluk t on t.id = v.taluk_id
                      join admin_area d on d.level = 1 and d.name = t.district
                      join admin_area at on at.level = 2 and at.name = t.name and at.parent_id = d.id
                      join admin_area av on av.level = 3 and av.name = v.name and av.parent_id = at.id
                      where f.village_id = v.id""")
        op.execute("""update farm f set admin_area_id = av.id from village v
                      join admin_area av on av.level = 3 and av.name = v.name and av.parent_id is null
                      where f.admin_area_id is null and f.village_id = v.id and v.taluk_id is null""")
        op.execute("""update farm f set admin_area_id = at.id from taluk t
                      join admin_area d on d.level = 1 and d.name = t.district
                      join admin_area at on at.level = 2 and at.name = t.name and at.parent_id = d.id
                      where f.admin_area_id is null and f.taluk_id = t.id""")
        op.execute("""
            with recursive chain as (
                select f.id as farm_id, a.id, a.level, a.level_name, a.name, a.parent_id
                from farm f join admin_area a on a.id = f.admin_area_id
                union all
                select c.farm_id, p.id, p.level, p.level_name, p.name, p.parent_id
                from chain c join admin_area p on p.id = c.parent_id
            )
            update farm f set admin_path = x.path
            from (select farm_id, jsonb_agg(jsonb_build_object('level', level, 'level_name', level_name,
                                                               'name', name) order by level) as path
                  from chain group by farm_id) x
            where x.farm_id = f.id
        """)
        op.execute("update rule_set set programme_code = 'areca-shivamogga'")
        op.execute("update alert a set programme_code = r.programme_code from rule_set r where r.id = a.rule_set_id")
        op.execute("""
            update rule_set_rule set definition = jsonb_set(definition, '{scope}',
                (coalesce(definition->'scope', '{}'::jsonb) - 'taluks')
                || jsonb_build_object('areas', coalesce(definition->'scope'->'taluks', 'null'::jsonb),
                                      'crops', null, 'regions', null, 'stages', null))
        """)
        op.execute("update app_user set territory = (territory - 'taluks') || "
                   "jsonb_build_object('areas', territory->'taluks') where territory ? 'taluks'")

    op.alter_column("rule_set", "programme_code", nullable=False)
    op.alter_column("alert", "programme_code", nullable=False)
    op.drop_constraint("rule_set_label_key", "rule_set", type_="unique")
    op.drop_index("uq_rule_set_one_live", table_name="rule_set")
    op.create_unique_constraint("uq_rule_set_programme_label", "rule_set", ["programme_code", "label"])
    op.create_index("uq_rule_set_live_per_programme", "rule_set", ["programme_code"], unique=True,
                    postgresql_where=sa.text("status = 'live'"))
    op.drop_index("uq_alert_open_per_farm_rule", table_name="alert")
    op.create_index("uq_alert_open_per_farm_rule", "alert", ["farm_id", "programme_code", "rule_code"], unique=True,
                    postgresql_where=sa.text("status in ('new','acknowledged','assigned','field_visit')"))

    op.drop_column("farm", "village_id")
    op.drop_column("farm", "taluk_id")
    op.drop_column("farm", "area_acres")
    op.drop_column("farm", "boundary_area_acres")
    op.drop_table("village")
    op.drop_table("taluk")
    op.create_index("ix_farm_region_crop", "farm", ["region_code", "crop_code"])
    op.create_index("ix_farm_admin_path", "farm", ["admin_path"], postgresql_using="gin")


def downgrade() -> None:
    raise NotImplementedError("0003 merges taluk/village into admin_area; restore from backup to go back")
