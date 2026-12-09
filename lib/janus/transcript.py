"""Reading Claude Code transcripts (spec 15): the one place that knows their row shape.

A transcript is JSON lines; an assistant row carries `message` with `id`, `model`,
`usage` and `content`. Agent transcripts repeat a message's rows while it streams, so
the last row of a message id is the one that counts. Rows that do not parse are
skipped; an unreadable file raises OSError (or TypeError for no path).
"""
import json


def assistant(path):
    """(row, message) for every assistant row, in order. Rows without a `type` count
    as assistant rows (older transcripts)."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message") if isinstance(row, dict) and \
                row.get("type", "assistant") == "assistant" else None
            if isinstance(msg, dict):
                yield row, msg


def messages(path):
    """[(message_id, model, usage, timestamp, row)] one per message id, the last row of
    each winning, in first-seen order. A final message whose rows carry no stop_reason
    yet is still streaming and is left out (when this version writes stop_reason)."""
    seen, out, done, last_keys = {}, [], {}, set()
    for row, msg in assistant(path):
        last_keys = set(msg)
        if not msg.get("usage") or not msg.get("id"):
            continue
        mid = msg["id"]
        done[mid] = done.get(mid) or msg.get("stop_reason") is not None
        item = (mid, msg.get("model"), msg["usage"], row.get("timestamp"), row)
        if mid in seen:
            out[seen[mid]] = item
        else:
            seen[mid] = len(out)
            out.append(item)
    if out and not done.get(out[-1][0]) and "stop_reason" in last_keys:
        out.pop()
    return out


def last_tool(path):
    """The name of the last tool the transcript's assistant called, or None."""
    last = None
    for _, msg in assistant(path):
        for c in msg.get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                last = c.get("name")
    return last


def last_main(path):
    """(model, usage, timestamp) of the last main-thread assistant row with usage."""
    last = None
    for row, msg in assistant(path):
        if row.get("type") == "assistant" and msg.get("usage") and not row.get("isSidechain"):
            last = (msg.get("model"), msg["usage"], row.get("timestamp"))
    return last
