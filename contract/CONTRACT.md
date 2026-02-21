# Bridge Contract v1

This contract defines the file-based integration between:
- Producer: `linkedin-comment-machine`
- Worker: `OpenOutreach` (`like_reshare` campaign)

## Transport

Append-only JSONL files:
- Ingress: `assets/bridge/ingress/events.jsonl`
- Egress: `assets/bridge/egress/outcomes.jsonl`

Each line is one JSON object.

## Event Schema (`bridge.event.v1`)

Required fields:
- `contract_version` (number) = `1`
- `type` (string) = `bridge.event.v1`
- `event_id` (string, unique idempotency key)
- `url` (string, original URL)
- `url_normalized` (string, normalized LinkedIn URL)
- `requested_action` (string: `like_only` or `like_and_reshare`)
- `source` (string)
- `created_at` (RFC3339 timestamp)

Optional fields:
- `group_id`
- `signal_message_id`
- `metadata` (object)

## Outcome Schema (`bridge.outcome.v1`)

Required fields:
- `contract_version` (number) = `1`
- `type` (string) = `bridge.outcome.v1`
- `event_id` (string, references ingress event)
- `url_normalized` (string)
- `state` (string: `completed`, `failed`, `skipped`)
- `processed_at` (RFC3339 timestamp)
- `run_id` (string)
- `worker` (object)

Optional fields:
- `requested_action`
- `applied_action`
- `source`
- `group_id`
- `signal_message_id`
- `failure_reason`
- `evidence_type`

`worker` object:
- `repo`: `OpenOutreach`
- `campaign`: `like_reshare`
- `handle`: account handle

## Idempotency

- Producer guarantees stable `event_id` for the same message-url pair.
- Worker emits at most one terminal outcome per `event_id`.
- Worker skips events with existing outcomes.

## Compatibility

- New fields may be added.
- Existing required fields must remain stable for v1.
