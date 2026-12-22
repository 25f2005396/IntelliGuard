"""activities, associations and identities

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

import app.database.base

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

OLD_TYPES = "type IN ('zone_entry', 'loitering', 'boundary_crossing')"
NEW_TYPES = (
    "type IN ('zone_entry', 'loitering', 'boundary_crossing', 'fall', 'running', "
    "'sudden_movement', 'inactivity', 'unattended_item', 'item_removed')"
)


def upgrade() -> None:
    op.create_table('authorized_identities',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('reference', sa.String(length=80), nullable=False),
    sa.Column('consent_note', sa.String(length=400), nullable=False),
    sa.Column('consent_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('expires_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_by_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name=op.f('fk_authorized_identities_created_by_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_authorized_identities'))
    )
    with op.batch_alter_table('authorized_identities', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_authorized_identities_expires_at'), ['expires_at'], unique=False)

    op.create_table('face_embeddings',
    sa.Column('identity_id', sa.Uuid(), nullable=False),
    sa.Column('encrypted_numbers', sa.Text(), nullable=False),
    sa.Column('model', sa.String(length=60), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['identity_id'], ['authorized_identities.id'], name=op.f('fk_face_embeddings_identity_id_authorized_identities'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_face_embeddings'))
    )
    with op.batch_alter_table('face_embeddings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_face_embeddings_identity_id'), ['identity_id'], unique=False)

    op.create_table('activity_rules',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('seconds', sa.Integer(), nullable=True),
    sa.Column('min_confidence', sa.Double(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('classes', sa.JSON(), nullable=False),
    sa.Column('severity', sa.String(length=16), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('schedule_mode', sa.String(length=8), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('schedule_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.CheckConstraint("kind IN ('fall', 'running', 'sudden_movement', 'inactivity', 'unattended_item', 'item_removed')", name=op.f('ck_activity_rules_kind')),
    sa.CheckConstraint("schedule_mode IN ('camera', 'always', 'own')", name=op.f('ck_activity_rules_schedule_mode')),
    sa.CheckConstraint("severity IN ('informational', 'low', 'medium', 'high', 'critical')", name=op.f('ck_activity_rules_severity')),
    sa.CheckConstraint('seconds BETWEEN 1 AND 86400', name=op.f('ck_activity_rules_seconds')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_activity_rules_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['schedule_id'], ['schedules.id'], name=op.f('fk_activity_rules_schedule_id_schedules'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_activity_rules')),
    sa.UniqueConstraint('camera_id', 'name', name=op.f('uq_activity_rules_camera_id_name'))
    )
    with op.batch_alter_table('activity_rules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_activity_rules_schedule_id'), ['schedule_id'], unique=False)

    op.create_table('camera_links',
    sa.Column('from_camera_id', sa.Uuid(), nullable=False),
    sa.Column('to_camera_id', sa.Uuid(), nullable=False),
    sa.Column('min_seconds', sa.Integer(), nullable=False),
    sa.Column('max_seconds', sa.Integer(), nullable=False),
    sa.Column('both_ways', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.CheckConstraint('from_camera_id <> to_camera_id', name=op.f('ck_camera_links_different_cameras')),
    sa.CheckConstraint('min_seconds >= 0 AND max_seconds > min_seconds', name=op.f('ck_camera_links_seconds')),
    sa.ForeignKeyConstraint(['from_camera_id'], ['cameras.id'], name=op.f('fk_camera_links_from_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['to_camera_id'], ['cameras.id'], name=op.f('fk_camera_links_to_camera_id_cameras'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_camera_links')),
    sa.UniqueConstraint('from_camera_id', 'to_camera_id', name=op.f('uq_camera_links_from_camera_id_to_camera_id'))
    )
    with op.batch_alter_table('camera_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_camera_links_to_camera_id'), ['to_camera_id'], unique=False)

    op.create_table('identity_sightings',
    sa.Column('identity_id', sa.Uuid(), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('track_number', sa.Integer(), nullable=False),
    sa.Column('seen_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('similarity', sa.Double(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('reviewed_at', app.database.base.UTCDateTime(timezone=True), nullable=True),
    sa.Column('reviewed_by', sa.String(length=254), nullable=True),
    sa.CheckConstraint("status IN ('possible', 'confirmed', 'rejected')", name=op.f('ck_identity_sightings_status')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_identity_sightings_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['identity_id'], ['authorized_identities.id'], name=op.f('fk_identity_sightings_identity_id_authorized_identities'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_identity_sightings')),
    sa.UniqueConstraint('identity_id', 'session_id', 'track_number', name=op.f('uq_identity_sightings_identity_id_session_id_track_number'))
    )
    with op.batch_alter_table('identity_sightings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_identity_sightings_camera_id'), ['camera_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_identity_sightings_identity_id'), ['identity_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_identity_sightings_seen_at'), ['seen_at'], unique=False)

    op.create_table('track_associations',
    sa.Column('from_camera_id', sa.Uuid(), nullable=False),
    sa.Column('from_session_id', sa.Uuid(), nullable=False),
    sa.Column('from_number', sa.Integer(), nullable=False),
    sa.Column('left_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('to_camera_id', sa.Uuid(), nullable=False),
    sa.Column('to_session_id', sa.Uuid(), nullable=False),
    sa.Column('to_number', sa.Integer(), nullable=False),
    sa.Column('appeared_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('colour_score', sa.Double(), nullable=False),
    sa.Column('time_score', sa.Double(), nullable=False),
    sa.Column('score', sa.Double(), nullable=False),
    sa.Column('from_picture', sa.String(length=120), nullable=False),
    sa.Column('to_picture', sa.String(length=120), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('reviewed_at', app.database.base.UTCDateTime(timezone=True), nullable=True),
    sa.Column('reviewed_by', sa.String(length=254), nullable=True),
    sa.CheckConstraint("status IN ('possible', 'confirmed', 'rejected')", name=op.f('ck_track_associations_status')),
    sa.ForeignKeyConstraint(['from_camera_id'], ['cameras.id'], name=op.f('fk_track_associations_from_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['to_camera_id'], ['cameras.id'], name=op.f('fk_track_associations_to_camera_id_cameras'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_track_associations')),
    sa.UniqueConstraint('from_session_id', 'from_number', 'to_session_id', 'to_number', name=op.f('uq_track_associations_from_session_id_from_number_to_session_id_to_number'))
    )
    with op.batch_alter_table('track_associations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_track_associations_appeared_at'), ['appeared_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_track_associations_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_track_associations_from_camera_id'), ['from_camera_id'], unique=False)
        batch_op.create_index('ix_track_associations_to', ['to_session_id', 'to_number'], unique=False)
        batch_op.create_index(batch_op.f('ix_track_associations_to_camera_id'), ['to_camera_id'], unique=False)

    with op.batch_alter_table('cameras', schema=None) as batch_op:
        batch_op.add_column(sa.Column('pose_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('faces_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))

    with op.batch_alter_table('detection_events', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('ck_detection_events_type'), type_='check')
        batch_op.create_check_constraint(batch_op.f('ck_detection_events_type'), NEW_TYPES)
        batch_op.add_column(sa.Column('activity_rule_id', sa.Uuid(), nullable=True))
        batch_op.create_index(batch_op.f('ix_detection_events_activity_rule_id'), ['activity_rule_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_detection_events_activity_rule_id_activity_rules'), 'activity_rules', ['activity_rule_id'], ['id'], ondelete='SET NULL')



def downgrade() -> None:
    # The older version cannot show these events. Their files are removed at its next start.
    op.execute("DELETE FROM detection_events WHERE " + OLD_TYPES.replace("IN", "NOT IN"))
    with op.batch_alter_table('detection_events', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_detection_events_activity_rule_id_activity_rules'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_detection_events_activity_rule_id'))
        batch_op.drop_column('activity_rule_id')
        batch_op.drop_constraint(batch_op.f('ck_detection_events_type'), type_='check')
        batch_op.create_check_constraint(batch_op.f('ck_detection_events_type'), OLD_TYPES)

    with op.batch_alter_table('cameras', schema=None) as batch_op:
        batch_op.drop_column('faces_enabled')
        batch_op.drop_column('pose_enabled')

    with op.batch_alter_table('track_associations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_track_associations_to_camera_id'))
        batch_op.drop_index('ix_track_associations_to')
        batch_op.drop_index(batch_op.f('ix_track_associations_from_camera_id'))
        batch_op.drop_index(batch_op.f('ix_track_associations_created_at'))
        batch_op.drop_index(batch_op.f('ix_track_associations_appeared_at'))

    op.drop_table('track_associations')
    with op.batch_alter_table('identity_sightings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_identity_sightings_seen_at'))
        batch_op.drop_index(batch_op.f('ix_identity_sightings_identity_id'))
        batch_op.drop_index(batch_op.f('ix_identity_sightings_camera_id'))

    op.drop_table('identity_sightings')
    with op.batch_alter_table('camera_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_camera_links_to_camera_id'))

    op.drop_table('camera_links')
    with op.batch_alter_table('activity_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_activity_rules_schedule_id'))

    op.drop_table('activity_rules')
    with op.batch_alter_table('face_embeddings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_face_embeddings_identity_id'))

    op.drop_table('face_embeddings')
    with op.batch_alter_table('authorized_identities', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_authorized_identities_expires_at'))

    op.drop_table('authorized_identities')
