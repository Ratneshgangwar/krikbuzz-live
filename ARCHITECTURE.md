# Match centre architecture

```mermaid
flowchart TD
    Timer[Simulator] --> Writer[Delivery transaction]
    Writer --> DB[(SQLite WAL)]
    Writer --> Hub[Per-client queues]
    Writer --> Worker[Commentary task]
    Worker --> Model[LLM provider]
    Worker --> Hub
    Web[Browser] --> API[HTTP API]
    API --> DB
    API --> Model
    API --> Hub
    Hub --> Web
```

## Persistence
Users store salted scrypt hashes and server-assigned roles. Sessions store hashes of random bearer tokens with expiry. Balls contain indexed sequence numbers and immutable delivery facts plus a replaceable commentary line. Predictions use a composite primary key of user, innings and over. Chat stores its author and timestamp. All tables belong to the sole match demo. Innings IDs increase across games and over numbers start at one, so a repeated fixture cannot collide with earlier picks.

## Delivery and replay
One event loop owns the SQLite writer. A delivery transaction stores the result and settles predictions, then publishes the ball. Registering a socket queue and capturing the latest sequence happen before yielding. The sender streams stored rows through that sequence and drains queued events afterward. Each socket has a separate writer. A slow consumer exceeding 256 pending events reconnects using its last applied sequence. A fresh browser loads the latest score and recent deliveries via HTTP.

## Cricket and predictions
Wides and no-balls add an extra without advancing the legal-ball count. The simulator models a simple one-run extra and no free-hit play. Legal-ball count drives over notation and current run rate. Teams alternate strike on odd bat runs and over endings. Innings end at five overs, ten wickets or a successful chase. A prediction targets the following over, including the first over of the next innings at the innings boundary. Its first delivery locks it, even a wide. Exact buckets earn ten points and adjacent buckets earn three. A shortened final over settles at innings end.

## AI grounding
A ball gets a factual template immediately. A background provider writes a short line using that delivery and a constrained grammar. A server validator checks the batter and outcome phrase before publishing it. Stored batting aggregates exclude extras. Q&A uses a bounded intent and server-formatted facts from the current innings. Unsupported intent returns a refusal. Chat moderation completes before insertion. With a provider configured, a failed moderation call returns 503.

## Scaling to 100,000 fans
Per-socket queue memory, JSON encoding and one event loop's network throughput limit this deployment. Long replay queries and unbounded historical HTTP responses increase SQLite read costs. The optional Compose topology uses Redis and a second gateway with the same local SQLite volume. For multiple machines, migrate to a shared database, shard gateways, publish committed events through a transactional outbox and page history internally. Each gateway would reconcile gaps against durable sequence history. Shared rate limiting and observability would also be needed.

## Portal and session boundaries
The user chooses a portal at sign-in. The server compares this choice with the stored role after verifying the password. Public signup always assigns fan. A privileged operator provisions admins locally or through host secrets. Each privileged request independently resolves the bearer token and stored role. Logout deletes the token hash.

## Optional delivery paths
The primary commits the delivery, dispatches local events, queues Redis publication and starts independent AI and wicket notification tasks. A gateway buffers Redis events while replaying shared storage. Its writer ignores duplicate ball sequences and reads any gaps from SQLite. Redis Pub/Sub is ephemeral; a Redis interruption can delay live updates. Gateways close affected WebSockets when the subscriber detects a disconnect. On reconnect the normal replay protocol applies. A transactional outbox would make publication retries durable across primary crashes.

Completed innings persist three highlights in summaries. Push subscriptions are stored separately; delivery uses VAPID and Web Push. The service worker caches the public shell only. The last public scorecard is saved on the device. Private API responses are excluded from the offline cache.
