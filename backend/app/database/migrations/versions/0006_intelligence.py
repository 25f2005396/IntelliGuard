"""intelligence

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

import app.database.base

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

OLD_TYPES = (
    "type IN ('zone_entry', 'loitering', 'boundary_crossing', 'fall', 'running', "
    "'sudden_movement', 'inactivity', 'unattended_item', 'item_removed')"
)
NEW_TYPES = OLD_TYPES.replace("'item_removed'", "'item_removed', 'anomaly', 'camera_offline'")
OLD_STATES = "evidence_status IN ('pending', 'ready', 'partial', 'failed', 'expired')"
NEW_STATES = OLD_STATES.replace("'pending'", "'none', 'pending'")
OLD_ACTIVITY = "kind IN ('note', 'status', 'assignment', 'confirmation', 'retention')"
NEW_ACTIVITY = OLD_ACTIVITY.replace("'retention'", "'retention', 'priority'")


def _replace_check(table: str, name: str, condition: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f(f'ck_{table}_{name}'), type_='check')
        batch_op.create_check_constraint(batch_op.f(f'ck_{table}_{name}'), condition)


def upgrade() -> None:
    op.create_table('correlation_rules',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('event_types', sa.JSON(), nullable=False),
    sa.Column('scope', sa.String(length=16), nullable=False),
    sa.Column('window_seconds', sa.Integer(), nullable=False),
    sa.Column('in_order', sa.Boolean(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=True),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.CheckConstraint("scope IN ('same_object', 'same_camera', 'linked_cameras')", name=op.f('ck_correlation_rules_scope')),
    sa.CheckConstraint('window_seconds BETWEEN 1 AND 86400', name=op.f('ck_correlation_rules_window_seconds')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_correlation_rules')),
    sa.UniqueConstraint('name', name=op.f('uq_correlation_rules_name'))
    )
    op.create_table('anomaly_baselines',
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=254), nullable=False),
    sa.Column('covers_from', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('covers_until', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('samples', sa.JSON(), nullable=False),
    sa.Column('sample_count', sa.Integer(), nullable=False),
    sa.Column('flagged_rate', sa.Double(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_anomaly_baselines_camera_id_cameras'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_anomaly_baselines'))
    )
    with op.batch_alter_table('anomaly_baselines', schema=None) as batch_op:
        batch_op.create_index('ix_anomaly_baselines_camera_id_created_at', ['camera_id', 'created_at'], unique=False)

    op.create_table('anomaly_settings',
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('allowed_rate', sa.Double(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.CheckConstraint('allowed_rate BETWEEN 0.001 AND 0.2', name=op.f('ck_anomaly_settings_allowed_rate')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_anomaly_settings_camera_id_cameras'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('camera_id', name=op.f('pk_anomaly_settings'))
    )
    op.create_table('incident_relationships',
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('source_event_id', sa.Uuid(), nullable=False),
    sa.Column('target_event_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('rule_name', sa.String(length=80), nullable=True),
    sa.Column('severity', sa.String(length=16), nullable=True),
    sa.Column('reason', sa.String(length=300), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("kind IN ('same_object', 'same_camera', 'repeat', 'combination')", name=op.f('ck_incident_relationships_kind')),
    sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], name=op.f('fk_incident_relationships_incident_id_incidents'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['source_event_id'], ['detection_events.id'], name=op.f('fk_incident_relationships_source_event_id_detection_events'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['target_event_id'], ['detection_events.id'], name=op.f('fk_incident_relationships_target_event_id_detection_events'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_relationships'))
    )
    with op.batch_alter_table('incident_relationships', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_relationships_incident_id'), ['incident_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_relationships_source_event_id'), ['source_event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incident_relationships_target_event_id'), ['target_event_id'], unique=False)

    op.create_table('operator_feedback',
    sa.Column('event_id', sa.Uuid(), nullable=True),
    sa.Column('camera_id', sa.Uuid(), nullable=True),
    sa.Column('event_type', sa.String(length=24), nullable=False),
    sa.Column('occurred_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('verdict', sa.String(length=16), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=True),
    sa.Column('author_label', sa.String(length=254), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("(event_id IS NULL) = (verdict = 'missed')", name=op.f('ck_operator_feedback_missed')),
    sa.CheckConstraint("verdict IN ('valid', 'false_positive', 'needs_review', 'missed')", name=op.f('ck_operator_feedback_verdict')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_operator_feedback_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['event_id'], ['detection_events.id'], name=op.f('fk_operator_feedback_event_id_detection_events'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_operator_feedback_user_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_operator_feedback')),
    sa.UniqueConstraint('event_id', name=op.f('uq_operator_feedback_event_id'))
    )
    with op.batch_alter_table('operator_feedback', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_operator_feedback_camera_id'), ['camera_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_operator_feedback_occurred_at'), ['occurred_at'], unique=False)

    _replace_check('detection_events', 'type', NEW_TYPES)
    _replace_check('detection_events', 'evidence_status', NEW_STATES)
    _replace_check('incident_activity', 'kind', NEW_ACTIVITY)
    with op.batch_alter_table('detection_events', schema=None) as batch_op:
        batch_op.alter_column('session_id',
               existing_type=sa.CHAR(length=32),
               nullable=True)
        batch_op.alter_column('track_number',
               existing_type=sa.INTEGER(),
               nullable=True)
        batch_op.alter_column('class_name',
               existing_type=sa.VARCHAR(length=20),
               nullable=True)
        batch_op.alter_column('confidence',
               existing_type=sa.DOUBLE(),
               nullable=True)
        batch_op.alter_column('model',
               existing_type=sa.VARCHAR(length=40),
               nullable=True)

    with op.batch_alter_table('incidents', schema=None) as batch_op:
        batch_op.add_column(sa.Column('priority_score', sa.Integer(), nullable=False, server_default='0'))
        batch_op.add_column(sa.Column('priority_factors', sa.JSON(), nullable=False, server_default='[]'))
        batch_op.add_column(sa.Column('priority_set_by', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('opened_by', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('description', sa.Text(), nullable=False, server_default=''))
        batch_op.alter_column('priority_reason',
               existing_type=sa.VARCHAR(length=300),
               type_=sa.String(length=600),
               existing_nullable=False)
    # So that the next event of an open incident does not look like a rise.
    op.execute(
        "UPDATE incidents SET priority_score = CASE priority WHEN 'low' THEN 20 WHEN 'medium' "
        "THEN 40 WHEN 'high' THEN 60 WHEN 'critical' THEN 80 ELSE 0 END"
    )

    with op.batch_alter_table('tracked_objects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('anomaly_score', sa.Double(), nullable=True))

    with op.batch_alter_table('zones', schema=None) as batch_op:
        batch_op.add_column(sa.Column('importance', sa.String(length=8), nullable=False, server_default='normal'))
        batch_op.create_check_constraint(batch_op.f('ck_zones_importance'), "importance IN ('low', 'normal', 'high')")



def downgrade() -> None:
    # The older version cannot show these. Their files are removed at its next start.
    op.execute("DELETE FROM detection_events WHERE " + OLD_TYPES.replace("IN", "NOT IN"))
    op.execute("DELETE FROM detection_events WHERE session_id IS NULL")
    op.execute("UPDATE detection_events SET evidence_status = 'failed' WHERE evidence_status = 'none'")
    op.execute("DELETE FROM incident_activity WHERE kind = 'priority'")
    op.execute("UPDATE incidents SET priority_reason = substr(priority_reason, 1, 300)")
    _replace_check('incident_activity', 'kind', OLD_ACTIVITY)
    _replace_check('detection_events', 'evidence_status', OLD_STATES)
    _replace_check('detection_events', 'type', OLD_TYPES)
    with op.batch_alter_table('zones', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('ck_zones_importance'), type_='check')
        batch_op.drop_column('importance')

    with op.batch_alter_table('tracked_objects', schema=None) as batch_op:
        batch_op.drop_column('anomaly_score')

    with op.batch_alter_table('incidents', schema=None) as batch_op:
        batch_op.alter_column('priority_reason',
               existing_type=sa.String(length=600),
               type_=sa.VARCHAR(length=300),
               existing_nullable=False)
        batch_op.drop_column('description')
        batch_op.drop_column('opened_by')
        batch_op.drop_column('priority_set_by')
        batch_op.drop_column('priority_factors')
        batch_op.drop_column('priority_score')

    with op.batch_alter_table('detection_events', schema=None) as batch_op:
        batch_op.alter_column('model',
               existing_type=sa.VARCHAR(length=40),
               nullable=False)
        batch_op.alter_column('confidence',
               existing_type=sa.DOUBLE(),
               nullable=False)
        batch_op.alter_column('class_name',
               existing_type=sa.VARCHAR(length=20),
               nullable=False)
        batch_op.alter_column('track_number',
               existing_type=sa.INTEGER(),
               nullable=False)
        batch_op.alter_column('session_id',
               existing_type=sa.CHAR(length=32),
               nullable=False)

    with op.batch_alter_table('operator_feedback', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_operator_feedback_occurred_at'))
        batch_op.drop_index(batch_op.f('ix_operator_feedback_camera_id'))

    op.drop_table('operator_feedback')
    with op.batch_alter_table('incident_relationships', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_incident_relationships_target_event_id'))
        batch_op.drop_index(batch_op.f('ix_incident_relationships_source_event_id'))
        batch_op.drop_index(batch_op.f('ix_incident_relationships_incident_id'))

    op.drop_table('incident_relationships')
    op.drop_table('anomaly_settings')
    with op.batch_alter_table('anomaly_baselines', schema=None) as batch_op:
        batch_op.drop_index('ix_anomaly_baselines_camera_id_created_at')

    op.drop_table('anomaly_baselines')
    op.drop_table('correlation_rules')
