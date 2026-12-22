"""detection and tracking

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

import app.database.base

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

TIME = app.database.base.UTCDateTime(timezone=True)


def upgrade() -> None:
    # Cameras that exist already keep working as before; an administrator turns detection on.
    with op.batch_alter_table('cameras') as batch_op:
        batch_op.add_column(sa.Column('detection_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('detection_fps', sa.Integer(), nullable=False, server_default='10'))
        batch_op.add_column(sa.Column('detection_confidence', sa.Double(), nullable=False, server_default='0.4'))
        batch_op.add_column(sa.Column('detection_classes', sa.JSON(), nullable=False, server_default='["person"]'))
    with op.batch_alter_table('cameras') as batch_op:
        for name in ('detection_enabled', 'detection_fps', 'detection_confidence', 'detection_classes'):
            batch_op.alter_column(name, server_default=None)

    op.create_table('tracking_sessions',
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('model', sa.String(length=40), nullable=False),
    sa.Column('started_at', TIME, nullable=False),
    sa.Column('ended_at', TIME, nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_tracking_sessions_camera_id_cameras'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tracking_sessions'))
    )
    op.create_index(op.f('ix_tracking_sessions_camera_id'), 'tracking_sessions', ['camera_id'])
    op.create_index(op.f('ix_tracking_sessions_ended_at'), 'tracking_sessions', ['ended_at'])
    op.create_table('tracked_objects',
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('camera_id', sa.Uuid(), nullable=False),
    sa.Column('track_number', sa.Integer(), nullable=False),
    sa.Column('class_name', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('first_seen_at', TIME, nullable=False),
    sa.Column('last_seen_at', TIME, nullable=False),
    sa.Column('best_confidence', sa.Double(), nullable=False),
    sa.Column('mean_confidence', sa.Double(), nullable=False),
    sa.Column('path', sa.JSON(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint("status IN ('active', 'lost', 'ended')", name=op.f('ck_tracked_objects_status')),
    sa.ForeignKeyConstraint(['camera_id'], ['cameras.id'], name=op.f('fk_tracked_objects_camera_id_cameras'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['session_id'], ['tracking_sessions.id'], name=op.f('fk_tracked_objects_session_id_tracking_sessions'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tracked_objects'))
    )
    op.create_index('ix_tracked_objects_camera_id_first_seen_at', 'tracked_objects', ['camera_id', 'first_seen_at'])
    op.create_index(op.f('ix_tracked_objects_last_seen_at'), 'tracked_objects', ['last_seen_at'])
    op.create_index(op.f('ix_tracked_objects_session_id'), 'tracked_objects', ['session_id'])


def downgrade() -> None:
    op.drop_table('tracked_objects')
    op.drop_table('tracking_sessions')
    with op.batch_alter_table('cameras') as batch_op:
        for name in ('detection_classes', 'detection_confidence', 'detection_fps', 'detection_enabled'):
            batch_op.drop_column(name)
