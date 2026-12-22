"""zones, schedules, events, evidence, alerts and incidents

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

import app.database.base

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

TIME = app.database.base.UTCDateTime(timezone=True)


def upgrade() -> None:
    op.create_table('schedules',
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('windows', sa.JSON(), nullable=False),
    sa.Column('exceptions', sa.JSON(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('updated_at', TIME, nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_schedules')),
    sa.UniqueConstraint('name', name=op.f('uq_schedules_name'))
    )
    op.create_table('boundaries',
    sa.Column('line', sa.JSON(), nullable=False),
    sa.Column('direction', sa.String(length=8), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('classes', sa.JSON(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('schedule_mode', sa.String(length=8), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('schedule_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('updated_at', TIME, nullable=False),
    sa.CheckConstraint("direction IN ('both', 'forward', 'backward')", name=op.f('ck_boundaries_direction')),
    sa.CheckConstraint("schedule_mode IN ('camera', 'always', 'own')", name=op.f('ck_boundaries_schedule_mode')),
    sa.CheckConstraint("severity IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_boundaries_severity')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_boundaries_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['schedule_id'], ['schedules.id'], name=op.f('fk_boundaries_schedule_id_schedules'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_boundaries')),
    sa.UniqueConstraint('camera_id', 'name', name=op.f('uq_boundaries_camera_id_name'))
    )
    with op.batch_alter_table('boundaries') as batch_op:
        batch_op.create_index(batch_op.f('ix_boundaries_schedule_id'), ['schedule_id'], unique=False)

    op.create_table('incidents',
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('priority', sa.String(length=16), nullable=False),
    sa.Column('priority_reason', sa.String(length=300), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=True),
    sa.Column('camera_name', sa.String(length=80), nullable=False),
    sa.Column('first_event_at', TIME, nullable=False),
    sa.Column('last_event_at', TIME, nullable=False),
    sa.Column('assignee_id', sa.Uuid(), nullable=True),
    sa.Column('confirmed_at', TIME, nullable=True),
    sa.Column('confirmed_by_id', sa.Uuid(), nullable=True),
    sa.Column('closed_at', TIME, nullable=True),
    sa.Column('keep_evidence', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('updated_at', TIME, nullable=False),
    sa.CheckConstraint("priority IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_incidents_priority')),
    sa.CheckConstraint("status IN ('new', 'acknowledged', 'investigating', 'resolved', 'false_positive')", name=op.f('ck_incidents_status')),
    sa.ForeignKeyConstraint(['assignee_id'], ['users.id'], name=op.f('fk_incidents_assignee_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_incidents_camera_id_cameras'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['confirmed_by_id'], ['users.id'], name=op.f('fk_incidents_confirmed_by_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incidents')),
    sa.UniqueConstraint('number', name=op.f('uq_incidents_number'))
    )
    with op.batch_alter_table('incidents') as batch_op:
        batch_op.create_index(batch_op.f('ix_incidents_assignee_id'), ['assignee_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_camera_id'), ['camera_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_incidents_last_event_at'), ['last_event_at'], unique=False)
        batch_op.create_index('ix_incidents_status_priority_last_event_at', ['status', 'priority', 'last_event_at'], unique=False)

    op.create_table('zones',
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('polygon', sa.JSON(), nullable=False),
    sa.Column('dwell_seconds', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('classes', sa.JSON(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('schedule_mode', sa.String(length=8), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('schedule_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('updated_at', TIME, nullable=False),
    sa.CheckConstraint("kind IN ('restricted', 'monitored')", name=op.f('ck_zones_kind')),
    sa.CheckConstraint("schedule_mode IN ('camera', 'always', 'own')", name=op.f('ck_zones_schedule_mode')),
    sa.CheckConstraint("severity IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_zones_severity')),
    sa.CheckConstraint('dwell_seconds BETWEEN 1 AND 86400', name=op.f('ck_zones_dwell_seconds')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_zones_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['schedule_id'], ['schedules.id'], name=op.f('fk_zones_schedule_id_schedules'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_zones')),
    sa.UniqueConstraint('camera_id', 'name', name=op.f('uq_zones_camera_id_name'))
    )
    with op.batch_alter_table('zones') as batch_op:
        batch_op.create_index(batch_op.f('ix_zones_schedule_id'), ['schedule_id'], unique=False)

    op.create_table('detection_events',
    sa.Column('type', sa.String(length=24), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=True),
    sa.Column('camera_name', sa.String(length=80), nullable=False),
    sa.Column('zone_id', sa.Uuid(), nullable=True),
    sa.Column('boundary_id', sa.Uuid(), nullable=True),
    sa.Column('rule_name', sa.String(length=80), nullable=False),
    sa.Column('incident_id', sa.Uuid(), nullable=True),
    sa.Column('grouped_by', sa.String(length=16), nullable=True),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('track_number', sa.Integer(), nullable=False),
    sa.Column('class_name', sa.String(length=20), nullable=False),
    sa.Column('confidence', sa.Double(), nullable=False),
    sa.Column('model', sa.String(length=40), nullable=False),
    sa.Column('occurred_at', TIME, nullable=False),
    sa.Column('ended_at', TIME, nullable=True),
    sa.Column('end_reason', sa.String(length=16), nullable=True),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('summary', sa.String(length=400), nullable=False),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('evidence_status', sa.String(length=8), nullable=False),
    sa.Column('evidence_error', sa.String(length=40), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("evidence_status IN ('pending', 'ready', 'partial', 'failed', 'expired')", name=op.f('ck_detection_events_evidence_status')),
    sa.CheckConstraint("severity IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_detection_events_severity')),
    sa.CheckConstraint("type IN ('zone_entry', 'loitering', 'boundary_crossing')", name=op.f('ck_detection_events_type')),
    sa.ForeignKeyConstraint(['boundary_id'], ['boundaries.id'], name=op.f('fk_detection_events_boundary_id_boundaries'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_detection_events_camera_id_cameras'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], name=op.f('fk_detection_events_incident_id_incidents'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['zone_id'], ['zones.id'], name=op.f('fk_detection_events_zone_id_zones'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_detection_events'))
    )
    with op.batch_alter_table('detection_events') as batch_op:
        batch_op.create_index(batch_op.f('ix_detection_events_boundary_id'), ['boundary_id'], unique=False)
        batch_op.create_index('ix_detection_events_camera_id_occurred_at', ['camera_id', 'occurred_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_detection_events_incident_id'), ['incident_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_detection_events_occurred_at'), ['occurred_at'], unique=False)
        batch_op.create_index('ix_detection_events_type_occurred_at', ['type', 'occurred_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_detection_events_zone_id'), ['zone_id'], unique=False)

    op.create_table('incident_activity',
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('author_id', sa.Uuid(), nullable=True),
    sa.Column('author_label', sa.String(length=254), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("kind IN ('note', 'status', 'assignment', 'confirmation', 'retention')", name=op.f('ck_incident_activity_kind')),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], name=op.f('fk_incident_activity_author_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], name=op.f('fk_incident_activity_incident_id_incidents'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_incident_activity'))
    )
    with op.batch_alter_table('incident_activity') as batch_op:
        batch_op.create_index(batch_op.f('ix_incident_activity_incident_id'), ['incident_id'], unique=False)

    op.create_table('alerts',
    sa.Column('incident_id', sa.Uuid(), nullable=False),
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('message', sa.String(length=400), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('acknowledged_at', TIME, nullable=True),
    sa.Column('acknowledged_by_id', sa.Uuid(), nullable=True),
    sa.Column('resolved_at', TIME, nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("severity IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_alerts_severity')),
    sa.CheckConstraint("status IN ('new', 'acknowledged', 'resolved')", name=op.f('ck_alerts_status')),
    sa.ForeignKeyConstraint(['acknowledged_by_id'], ['users.id'], name=op.f('fk_alerts_acknowledged_by_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['event_id'], ['detection_events.id'], name=op.f('fk_alerts_event_id_detection_events'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['incident_id'], ['incidents.id'], name=op.f('fk_alerts_incident_id_incidents'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alerts'))
    )
    with op.batch_alter_table('alerts') as batch_op:
        batch_op.create_index(batch_op.f('ix_alerts_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_alerts_incident_id'), ['incident_id'], unique=False)
        batch_op.create_index('ix_alerts_status_created_at', ['status', 'created_at'], unique=False)

    op.create_table('evidence',
    sa.Column('event_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('storage_key', sa.String(length=120), nullable=False),
    sa.Column('media_type', sa.String(length=40), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('starts_at', TIME, nullable=False),
    sa.Column('ends_at', TIME, nullable=False),
    sa.Column('created_at', TIME, nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("kind IN ('snapshot', 'clip')", name=op.f('ck_evidence_kind')),
    sa.ForeignKeyConstraint(['event_id'], ['detection_events.id'], name=op.f('fk_evidence_event_id_detection_events'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_evidence')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_evidence_storage_key'))
    )
    with op.batch_alter_table('evidence') as batch_op:
        batch_op.create_index(batch_op.f('ix_evidence_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_evidence_event_id'), ['event_id'], unique=False)

    with op.batch_alter_table('cameras') as batch_op:
        batch_op.add_column(sa.Column('schedule_id', sa.Uuid(), nullable=True))
        batch_op.create_index(batch_op.f('ix_cameras_schedule_id'), ['schedule_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_cameras_schedule_id_schedules'), 'schedules', ['schedule_id'], ['id'], ondelete='RESTRICT')

    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('email_alerts_from', sa.String(length=16), nullable=True))



def downgrade() -> None:
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('email_alerts_from')
    with op.batch_alter_table('cameras') as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_cameras_schedule_id_schedules'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_cameras_schedule_id'))
        batch_op.drop_column('schedule_id')
    for table in ('evidence', 'alerts', 'incident_activity', 'detection_events', 'zones', 'boundaries', 'incidents', 'schedules'):
        op.drop_table(table)
