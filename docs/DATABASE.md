# Database design

Keys are UUIDs. Timestamps are UTC. Tables are migrated in the phase that first uses them, so the
schema never contains tables without code behind them.

## Migrated (Phases 1 to 3)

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

## Planned

| Phase | Table | Key relationships and columns |
|---|---|---|
| 4 | `zones`, `zone_schedules` | `camera_id`, `polygon` JSON in normalised coordinates, `type`, `severity` |
| 4 | `boundaries` | `camera_id`, `line` JSON, `prohibited_direction` |
| 4 | `detection_rules` | `camera_id`, `zone_id`, `boundary_id`, `rule_type`, `parameters` JSON |
| 4 | `detection_events` | `rule_id`, `tracked_object_id`, `occurred_at`, `confidence`, `explanation` JSON, `dedup_key` unique |
| 4 | `evidence` | `event_id`, `storage_key`, `sha256`, `media_type`, `expires_at` |
| 4 | `alerts`, `notifications` | `event_id`, `incident_id`, `assignee_id`, `acknowledged_at`, `read_at` |
| 4 | `incidents`, `incident_notes` | `status`, `priority`, `assignee_id`, `confirmed_by` |
| 5 | `authorized_identities`, `face_embeddings` | Consent record, encrypted vector, `expires_at` |
| 6 | `incident_relationships` | `source_event_id`, `target_event_id`, `relation`, `reason`, `score` |
| 8 | `floor_plans`, `camera_placements` | Image key, position, coverage polygon |
| 9 | `datasets`, `experiments`, `experiment_results` | Version, split checksums, configuration, seed, metrics |
| 9 | `operator_feedback` | `event_id`, `verdict`, `user_id` |

Planned indexes: `detection_events(camera_id, occurred_at)`, `detection_events(rule_type, occurred_at)`,
`incidents(status, priority, created_at)`.

Images and video never enter the database, only a storage key and checksum.
