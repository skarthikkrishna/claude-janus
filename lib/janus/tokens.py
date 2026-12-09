"""Order tokens (spec 8.1): `<feature>.<scope>.<task>.<role letter><attempt>`, for
example `f3.s1.t04.b2`. Janus issues every token; whoever relays one carries it
verbatim. This module is the only place the format is written or read.
"""
import re

ROLES = {"p": "planner", "r": "reviewer", "b": "builder", "j": "judge", "c": "cartographer"}
TOKEN = re.compile(r"^(f\d+)\.(s\d+)\.(t\d+)\.([%s])(\d+)$" % "".join(ROLES))


class BadToken(ValueError):
    pass


def make(feature, scope, task, letter, attempt):
    return "%s.%s.%s.%s%d" % (feature, scope, task, letter, attempt)


def prefix(feature, scope, task, letter):
    """A token without its attempt number: what the attempts of one order share."""
    return "%s.%s.%s.%s" % (feature, scope, task, letter)


def parse(tok):
    m = TOKEN.match(tok or "")
    if not m:
        raise BadToken("%r is not an order token" % tok)
    return {"feature": m.group(1), "scope": m.group(2), "task": m.group(3),
            "role": ROLES[m.group(4)], "attempt": int(m.group(5))}


def role_of(tok):
    """The role a token is for, by its letter; a builder when the letter is unknown."""
    return ROLES.get(tok.rsplit(".", 1)[-1][:1], "builder")


def agent_type(role):
    """The plugin agent that may take an order of this role."""
    return "janus:" + role
