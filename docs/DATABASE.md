# Database design

Keys are UUIDs. Timestamps are UTC. Tables are migrated in the phase that first uses them, so the
schema never contains tables without code behind them.

## Migrated (Phases 1 to 10)

| Table | Key columns | Notes |
|---|---|---|
| `roles` | `key` unique, `name`, `is_system` | Four system roles |
| `permissions` | `key` primary key, `description` | Synced from the code catalogue |
| `role_permissions` | `role_id`, `permission_key` | Composite primary key |
| `users` | `email` and `username` unique, `password_hash` nullable, `role_id`, `is_active`, `failed_login_count`, `locked_until`, `last_login_at` | A null hash means the setup link is unused |
| `user_sessions` | `user_id`, `token_hash`, `previous_token_hash`, `rotated_at`, `expires_at`, `revoked_at`, `ip_address`, `user_agent` | One row per sign-in |
| `password_tokens` | `user_id`, `token_hash` unique, `expires_at`, `used_at` | Setup and reset links |
| `system_settings` | `key` primary key, `value` JSON, `updated_by` | Only settings that have an effect |
| `audit_logs` | `action`, `outcome`, `actor_id`, `actor_label`, `target_type`, `target_id`, `details` JSON, `request_id`, `ip_address` | No update or delete path; the label outlives the user |
| `camera_groups` | `name` unique | Deleting a group keeps its cameras |
| `videos` | `storage_key` unique, `original_name`, `size_bytes`, `width`, `height` | The file is in the storage folder |
| `cameras` | `name` unique, `group_id`, `source_type`, `encrypted_source`, `source_label`, `webcam_index`, `video_id` unique, `max_width`, `target_fps`, `is_enabled`, `last_connected_at` | `is_enabled` is what the operator asked for; the live state is held in memory |
| `camera_health` | `camera_id`, `observed_at`, `status`, `error`, `is_transition`, `captured_fps`, `processed_fps`, `latency_ms` | Kept for `IG_HEALTH_RETENTION_DAYS` |
| `cameras` (added) | `detection_enabled`, `detection_fps`, `detection_confidence`, `detection_classes` JSON | Off for cameras that existed before this migration |
| `tracking_sessions` | `camera_id`, `model`, `started_at`, `ended_at` | One uninterrupted connection |
| `tracked_objects` | `session_id`, `camera_id`, `track_number`, `class_name`, `status`, `first_seen_at`, `last_seen_at`, `best_confidence`, `mean_confidence`, `path` JSON | Path points are seconds since first seen, x and y. Kept for `IG_TRACK_RETENTION_DAYS` |
| `schedules` | `name` unique, `windows` JSON, `exceptions` JSON | Weekly windows and dated exceptions, in local time |
| `zones` | `camera_id`, `name`, `kind`, `polygon` JSON, `classes` JSON, `severity`, `dwell_seconds`, `is_enabled`, `schedule_mode`, `schedule_id` | Name unique per camera. Points are fractions of the picture |
| `boundaries` | `camera_id`, `name`, `line` JSON, `direction`, and the same rule columns | |
| `detection_events` | `type`, `severity`, `camera_id`, `zone_id`, `boundary_id`, `rule_name`, `incident_id`, `grouped_by`, `session_id`, `track_number`, `confidence`, `model`, `occurred_at`, `ended_at`, `end_reason`, `summary`, `details` JSON, `evidence_status` | Copies names and the shape, so it stays readable after a zone or camera is removed |
| `evidence` | `event_id`, `kind`, `storage_key` unique, `media_type`, `size_bytes`, `sha256`, `starts_at`, `ends_at` | The file is in the storage folder |
| `incidents` | `number` unique, `title`, `status`, `priority`, `priority_reason`, `camera_id`, `assignee_id`, `confirmed_at`, `confirmed_by_id`, `closed_at`, `keep_evidence` | |
| `alerts` | `incident_id`, `event_id`, `severity`, `message`, `status`, `acknowledged_at`, `acknowledged_by_id`, `resolved_at` | |
| `incident_activity` | `incident_id`, `kind`, `text`, `author_id`, `author_label` | Notes and every change by a person. Never edited |
| `activity_rules` | `camera_id`, `name`, `kind`, `seconds`, `min_confidence`, and the same rule columns | `detection_events` refers to it with `activity_rule_id` |
| `camera_links` | `from_camera_id`, `to_camera_id`, `min_seconds`, `max_seconds`, `both_ways` | Between which cameras movements are suggested |
| `track_associations` | Camera, session and number of both tracks, `colour_score`, `time_score`, `score`, `status`, `reviewed_by`, picture keys | Unique per pair of tracks. Kept as long as tracks |
| `authorized_identities` | `name`, `reference`, `consent_note`, `consent_at`, `expires_at`, `is_active`, `created_by_id` | |
| `face_embeddings` | `identity_id`, `encrypted_numbers`, `model` | Deleted when consent ends. No portrait is kept |
| `identity_sightings` | `identity_id`, `camera_id`, `session_id`, `track_number`, `seen_at`, `similarity`, `status`, `reviewed_by` | Only for enrolled people |
| `cameras`, `users` (added) | `schedule_id`; `email_alerts_from` | |
| `correlation_rules` | `name` unique, `event_types` JSON, `scope`, `window_seconds`, `in_order`, `severity` | |
| `incident_relationships` | `incident_id`, `source_event_id`, `target_event_id`, `kind`, `rule_name`, `severity`, `reason` | Never changed. Names are copied from the rule |
| `anomaly_settings` | `camera_id` primary key, `is_enabled`, `allowed_rate`, `severity` | |
| `anomaly_baselines` | `camera_id`, `covers_from`, `covers_until`, `samples` JSON, `sample_count`, `flagged_rate`, `created_by` | Numbers only. Emptied when a newer one replaces it |
| `operator_feedback` | `event_id` unique, `camera_id`, `event_type`, `occurred_at`, `verdict`, `note`, `user_id` | `event_id` is null for missed events |
| `incidents`, `zones`, `tracked_objects` (added) | `priority_score`, `priority_factors` JSON, `priority_set_by`, `opened_by`, `description`; `importance`; `anomaly_score` | Events about a camera have no track |
| `floor_plans` | `name` unique, `level`, `storage_key`, `width`, `height` | The picture is in the storage folder |
| `camera_placements` | `floor_plan_id`, `camera_id` unique, `x`, `y`, `direction`, `angle`, `reach` | An estimate drawn by hand |
| `floor_areas` | `floor_plan_id`, `name`, `kind`, `polygon` JSON, `zone_id` | |
| `movement_totals` | `camera_id`, `starts_at`, `subject` (unique together), `minutes`, `observed_seconds`, `tracks`, `seconds`, `peak`, `cells` JSON, `zones` JSON | No track numbers. Kept for `IG_ANALYTICS_RETENTION_DAYS` |
| `datasets` | name and version unique, folder, kind, license, checksum, statistics, problems | A checked version; files stay in `storage/datasets` |
| `experiments` | dataset_id (restrict), config, status, metrics, rows, curve, environment, repeat_of | Results are never edited |
| `system_samples` | `observed_at`, use of processor, memory, storage and GPU, `database_ms`, cameras, pictures, `queued`, `request_p95_ms`, `alert_p95_ms`, `errors` | One a minute. Kept `IG_METRICS_RETENTION_DAYS` (30) |
| `error_reports` | `logger`, `message`, `exception`, `location`, `count`, `first_seen_at`, `last_seen_at` | Errors at the same place share a row. Without the values that were filled in, which could be personal or secret |

Images and video never enter the database, only a storage key and checksum.
