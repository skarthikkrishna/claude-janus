# Observability — check these

- Emit structured logs (JSON or key=value fields), never bare interpolated strings; a log line a machine can't parse can't be queried during an incident.
- Assign a correlation/trace id at the entry edge (request in, message consumed, batch started) and propagate it through every downstream call, queue message, and log line — one failing request must be followable end to end.
- Log at boundaries and failures: request in/out, external calls, publish/consume, job start/finish, every error. Never log every line — per-step noise buries the failure it was meant to expose.
- Make each log line actionable: the id of the thing (order id, partition/offset, batch id) plus the decision taken, never a bare "error occurred".
- Log each error once, at the layer that handles it — no log-and-rethrow at every level up the stack.
- Never put PII, secrets, tokens, or full payloads in logs, metric labels, or trace attributes; log opaque identifiers and redact known-sensitive fields at the emitter.
- Put a metric on every path the NFRs name: a committed "search <500ms" or "ingest lag <5m" without a matching histogram/counter is unverifiable — wire the metric with the code, not after.
- On request paths measure rate, errors, and duration; on async paths measure backlog (queue depth, consumer lag, watermark delay). Pick by shape, don't apply one template.
- Latency is histograms/percentiles, never averages — an average hides the tail the NFR is about.
- Bound metric label cardinality: no user ids, raw URLs, or unbounded values in labels.
- Assign log levels by required action: ERROR = someone must act, WARN = degraded but handled, INFO = boundary event. Expected failures (validation, 4xx) are not ERROR.
- An alert must name the action its receiver takes ("consumer lag >10m → scale or restart the consumer"); if no action exists, it is a dashboard panel, not an alert.
- Alert on symptoms users feel (error rate, latency, data staleness), not on causes (CPU, memory) unless the cause itself is directly actionable.
- Health/readiness checks must exercise real dependencies (DB, broker, downstream), not just report "process up".
- Test telemetry like code: trigger the failure and confirm the log line, metric increment, and alert condition actually fire.
