"""The meter (spec 15, 18; P2-08).

- `read_rows(path)`: assistant rows of a transcript, de-duplicated by message id
  (transcripts repeat a message's row once per content block).
- `cost(model, usage)`: USD from `data/prices.json` by token class, cache writes
  per lifetime (probe 0.12: the transcript keeps the split; without it, writes
  are charged at the 1-hour price), and a model's prompt-size step.
- `ingest(home, path, ...)`: append the rows not yet recorded to the month file
  `local/meter/<yyyy-mm>.jsonl`; an unreadable transcript is charged the role's
  ceiling, never zero. Main thread at `Stop`, agents at stop step 1.
- `month_total()`, `gate()`: 80% and 100% of `monthly_usd x share`.
- `projected()`: tasks x the role profile's mean, plus the conductor's share.
The meter sees this machine's bound sessions and their agents only, and its 5%
claim covers the direct route only.
"""
import datetime
import json
import os

from janus import hostos, store, workspace

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "prices.json")
PRICE_MAX_AGE_DAYS = 60


def prices():
    with open(DATA) as f:
        return json.load(f)


def resolve(model, table=None):
    t = table or prices()
    m = (model or "").strip()
    if m in t["models"]:
        return m
    if m in t["aliases"]:
        return t["aliases"][m]
    for full in t["models"]:  # dated or suffixed ids, e.g. claude-haiku-5-5-20261101
        if m.startswith(full):
            return full
    return None


def prompt_tokens(u):
    return (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
            + u.get("cache_creation_input_tokens", 0))


def cost(model, u, table=None):
    """(usd, flags). flags: unpriced (model not in the table), over_step."""
    t = table or prices()
    name = resolve(model, t)
    flags = {}
    if name is None:  # never free: priced at the dearest model, and flagged
        name = max(t["models"], key=lambda m: t["models"][m]["output"])
        flags["unpriced"] = True
    p = t["models"][name]
    u = {k: (v or 0) if not isinstance(v, dict) else v for k, v in u.items()}
    cc = u.get("cache_creation")
    total_w = u.get("cache_creation_input_tokens", 0)
    if isinstance(cc, dict):
        w5, w1 = cc.get("ephemeral_5m_input_tokens") or 0, cc.get("ephemeral_1h_input_tokens") or 0
        w1 += max(total_w - w5 - w1, 0)  # an unsplit remainder is charged at the 1-hour price
    else:
        w5, w1 = 0, total_w
    usd = (u.get("input_tokens", 0) * p["input"] + u.get("output_tokens", 0) * p["output"]
           + u.get("cache_read_input_tokens", 0) * p["cache_read"]
           + w5 * p["cache_write_5m"] + w1 * p["cache_write_1h"]) / 1e6
    step = p.get("step")
    if step and prompt_tokens(u) > step["above_prompt_tokens"]:
        usd *= step["factor"]
        flags["over_step"] = True
    return usd, flags


def read_rows(path, *, with_ts=False):
    """[(message_id, model, usage)] in order, one per message id (the last row of a
    message wins). A final message whose rows carry no stop_reason yet is still
    streaming and is left for the next read."""
    seen, out, ts, done = {}, [], {}, {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message") if row.get("type", "assistant") == "assistant" else None
            if not isinstance(msg, dict) or not msg.get("usage") or not msg.get("id"):
                continue
            ts[msg["id"]] = row.get("timestamp")
            done[msg["id"]] = done.get(msg["id"]) or msg.get("stop_reason") is not None
            if msg["id"] in seen:
                out[seen[msg["id"]]] = (msg["id"], msg.get("model"), msg["usage"])  # last wins
                continue
            seen[msg["id"]] = len(out)
            out.append((msg["id"], msg.get("model"), msg["usage"]))
    if out and not done.get(out[-1][0]) and "stop_reason" in _last_msg_keys(path):
        out.pop()
    if with_ts:
        return [(m, mo, u, ts.get(m)) for m, mo, u in out]
    return out


def _last_msg_keys(path):
    """Keys of the last assistant message (old transcripts may lack stop_reason)."""
    keys = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type", "assistant") == "assistant" and isinstance(row.get("message"), dict):
                keys = set(row["message"])
    return keys


def month_of(now=None):
    return (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m")


def month_rows(home, month=None):
    try:
        return store.read_jsonl(home.meter_month(month or month_of()))
    except (OSError, store.StoreError):
        return []


def ingest(home, path, *, role, feature, session, agent=None, now=None, table=None):
    """Record a transcript's new rows. Returns {usd, messages, over_step, unreadable}."""
    t = table or prices()
    month = month_of(now)
    mpath = home.meter_month(month)
    mpath.parent.mkdir(parents=True, exist_ok=True)
    ts = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lock = home.lock_file("meter-" + month)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with hostos.lock(lock, timeout=10):
        prev = _prev_month(month)
        have = {r.get("id") for r in month_rows(home, month)} | \
            {r.get("id") for r in month_rows(home, prev)}
        try:
            rows = read_rows(path, with_ts=True) if path else None
        except OSError:
            rows = None
        if rows is None:
            key = "ceiling:%s:%s" % (session, agent or "main")
            if key in have:
                return {"usd": 0.0, "messages": 0, "over_step": 0, "unreadable": True}
            usd = float(t["role_ceiling_usd"].get(role, max(t["role_ceiling_usd"].values())))
            store.append_jsonl(mpath, {"id": key, "ts": ts, "role": role, "feature": feature,
                                       "session": session, "agent": agent, "usd": usd,
                                       "ceiling": True})
            return {"usd": usd, "messages": 0, "over_step": 0, "unreadable": True}
        usd_sum, n, over = 0.0, 0, 0
        for mid, model, u, rts in rows:
            if mid in have:
                continue
            usd, flags = cost(model, u, t)
            rmonth = (rts or "")[:7] if (rts or "")[:7] in (month, prev) else month
            rec = {"id": mid, "ts": rts or ts, "model": model, "role": role, "feature": feature,
                   "session": session, "agent": agent, "usd": round(usd, 8),
                   "tokens": {k: u.get(k, 0) for k in ("input_tokens", "output_tokens",
                                                      "cache_read_input_tokens",
                                                      "cache_creation_input_tokens")}}
            rec.update(flags)
            store.append_jsonl(home.meter_month(rmonth), rec)
            usd_sum += usd
            n += 1
            over += 1 if flags.get("over_step") else 0
        return {"usd": round(usd_sum, 8), "messages": n, "over_step": over, "unreadable": False}


def _prev_month(month):
    y, m = int(month[:4]), int(month[5:7])
    return "%04d-%02d" % ((y - 1, 12) if m == 1 else (y, m - 1))


def month_total(home, month=None):
    return round(sum(r.get("usd", 0.0) for r in month_rows(home, month)), 6)


def budget(home):
    b = workspace.read(home).get("budget") or {}
    try:
        return float(b.get("monthly_usd") if b.get("monthly_usd") is not None else 2000) * \
            float(b.get("share") if b.get("share") is not None else 1.0)
    except (TypeError, ValueError):
        return 2000.0  # a malformed budget never stops releases; the doctor reports it


def gate(home, month=None):
    """None, 'budget_80' or 'budget_100' for this month's spend."""
    cap = budget(home)
    spent = month_total(home, month)
    if cap <= 0 or spent >= cap:
        return "budget_100"
    if spent >= 0.8 * cap:
        return "budget_80"
    return None


def conductor_turn_usd(context_tokens, *, warm, model="claude-opus-5-5", lifetime="1h",
                       output_tokens=1000, table=None):
    """Spec 15's model of one main-session turn: a warm turn reads the context from
    cache; a cold one writes it again at the cache-write price of its lifetime."""
    u = {"output_tokens": output_tokens}
    if warm:
        u["cache_read_input_tokens"] = context_tokens
    else:
        u["cache_creation_input_tokens"] = context_tokens
        u["cache_creation"] = {"ephemeral_%s_input_tokens" % lifetime: context_tokens}
    return cost(model, u, table)[0]


def role_means(home, now=None):
    """{role: {"mean_usd", "runs"}}: what one agent run of each role has cost on this
    machine, from this month's and last month's rows. One run is one agent."""
    month = month_of(now)
    runs = {}
    for r in month_rows(home, _prev_month(month)) + month_rows(home, month):
        if r.get("role") and r.get("role") != "main" and r.get("agent"):
            key = (r["role"], r.get("session"), r["agent"])
            runs[key] = runs.get(key, 0.0) + float(r.get("usd") or 0)
    out = {}
    for (role, _, _), usd in runs.items():
        m = out.setdefault(role, {"mean_usd": 0.0, "runs": 0})
        m["mean_usd"], m["runs"] = m["mean_usd"] + usd, m["runs"] + 1
    for m in out.values():
        m["mean_usd"] = m["mean_usd"] / m["runs"]
    return out


def projected(tasks_by_role, profiles, *, conductor=None):
    """Plan-card projection: sum over roles of count x the profile's measured mean
    (`mean_usd`, from calibration), plus the conductor's turns. A role without a
    measured mean is named in `unknown` instead of guessed."""
    total, unknown = 0.0, []
    for role, n in tasks_by_role.items():
        mean = (profiles.get(role) or {}).get("mean_usd")
        if mean is None:
            unknown.append(role)
            continue
        total += n * float(mean)
    if conductor:
        total += sum(conductor_turn_usd(conductor["context"], warm=w,
                                        model=conductor.get("model", "claude-opus-5-5"))
                     for w in conductor.get("turns", []))
    return {"usd": round(total, 4), "unknown": unknown}


def check_prices(model=None, *, today=None):
    """Doctor: (ok, detail) for the price table's age and coverage."""
    t = prices()
    day = today or datetime.date.today()
    age = (day - datetime.date.fromisoformat(t["checked_on"])).days
    if age > PRICE_MAX_AGE_DAYS:
        return False, "price table checked %d days ago (over %d)" % (age, PRICE_MAX_AGE_DAYS)
    if model and resolve(model, t) is None:
        return False, "no price for model %s" % model
    return True, "checked %s (%d days ago)" % (t["checked_on"], age)


def check_transcript(path):
    """Doctor: (ok, detail): the usage fields the meter and the context sensor read
    are present on this Claude Code version's transcript."""
    try:
        rows = read_rows(path)
    except OSError as e:
        return False, "transcript unreadable: %s" % e
    if not rows:
        return False, "no assistant row with usage"
    _, model, u = rows[-1]
    need = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    missing = [k for k in need if k not in u]
    if missing:
        return False, "usage lacks %s" % ", ".join(missing)
    if not isinstance(u.get("cache_creation"), dict):
        return True, "no cache-write split; writes charged at the 1-hour price"
    return True, "usage fields present (%s)" % model
