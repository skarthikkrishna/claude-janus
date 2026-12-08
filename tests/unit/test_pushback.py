"""P3-03: the reviewer item shape, admission and irreversible forcing (spec 10)."""
import json
import unittest

from janus import pushback


def item(**kw):
    it = {"topic": "retry-semantics", "severity": "P1", "kind": "fork", "anchor": "R3",
          "outcomes": ["retries forever", "gives up after 3"], "question": "Cap retries?",
          "why": "unbounded retries hammer the provider",
          "options": [{"label": "Cap at 3", "pros": "", "cons": ""},
                      {"label": "No cap", "pros": "", "cons": ""}],
          "recommend": 0, "reversible": True}
    it.update(kw)
    return it


CTX = {"requirement_ids": ["R1", "R2", "R3"], "line_count": lambda p: {"src/a.py": 40}.get(p),
       "security_paths": ["src/auth/"], "external_consumers": False}


class Shape(unittest.TestCase):
    def test_four_options_rejected(self):
        opts = [{"label": "o%d" % i} for i in range(4)]
        items, problems = pushback.validate(json.dumps([item(options=opts)]))
        self.assertEqual(items, [])
        self.assertTrue(any("4 options" in p for p in problems), problems)

    def test_every_problem_reported_and_you_decide_refused(self):
        bad = item(severity="P9", kind="nit", recommend=5, topic="Not A Slug",
                   options=[{"label": "You decide"}])
        _, problems = pushback.validate(json.dumps([bad, "x"]))
        self.assertGreaterEqual(len(problems), 5, problems)

    def test_empty_list_is_fine(self):
        self.assertEqual(pushback.validate("[]"), ([], []))


class Admission(unittest.TestCase):
    def test_p1_without_anchor_demoted(self):
        [a] = pushback.admit([item(anchor="R9")], CTX)
        self.assertEqual((a["severity"], a["demoted_from"]), ("P2", "P1"))
        [b] = pushback.admit([item(anchor="the retry part")], CTX)
        self.assertEqual(b["severity"], "P2")

    def test_p0_needs_two_distinct_outcomes(self):
        [a] = pushback.admit([item(severity="P0", outcomes=["breaks", "Breaks "])], CTX)
        self.assertEqual(a["severity"], "P2")

    def test_path_anchor_resolves_at_the_base(self):
        [ok] = pushback.admit([item(anchor="src/a.py:12")], CTX)
        self.assertEqual(ok["severity"], "P1")
        [past] = pushback.admit([item(anchor="src/a.py:99")], CTX)
        self.assertEqual(past["severity"], "P2")

    def test_p2_untouched(self):
        [a] = pushback.admit([item(severity="P2", anchor="nowhere")], CTX)
        self.assertNotIn("demoted_from", a)


class Forcing(unittest.TestCase):
    def test_security_path_loses_you_decide(self):
        it = item(anchor="src/auth/token.py:3", why="tokens in src/auth/token.py leak")
        self.assertIn("You decide", pushback.card_options(it))
        [a] = pushback.admit([it], CTX)
        self.assertEqual((a["reversible"], a["irreversible"]), (False, "security"))
        self.assertNotIn("You decide", pushback.card_options(a))

    def test_migration_and_deletion_classes(self):
        [m] = pushback.admit([item(why="needs db/migrations/0004_add.sql")], CTX)
        self.assertEqual(m["irreversible"], "migration")
        [d] = pushback.admit([item(question="Delete the old rows?")], CTX)
        self.assertEqual(d["irreversible"], "deletion")
        [plain] = pushback.admit([item()], CTX)
        self.assertTrue(plain["reversible"])

    def test_exported_surface_needs_consumers(self):
        it = item(question="Rename the API field?")
        [a] = pushback.admit([it], CTX)
        self.assertTrue(a["reversible"])
        [b] = pushback.admit([it], dict(CTX, external_consumers=True))
        self.assertEqual(b["irreversible"], "exported_surface")


if __name__ == "__main__":
    unittest.main()


def many(n, **kw):
    return [dict(item(topic="t%d" % i, **kw)) for i in range(n)]


class Round(unittest.TestCase):
    """P3-04: budget, the one-card round, Go through them, topics, delta-only rounds."""

    def admitted(self, items):
        return pushback.admit(items, CTX)

    def test_nine_items_one_card_three_questions_and_the_fourth(self):
        card, rec = pushback.compose(self.admitted(many(9)))
        qs = card["detail"]["questions"]
        self.assertEqual([q["header"] for q in qs], ["Q1", "Q2", "Q3", "More"])
        self.assertEqual(qs[3]["options"], ["Accept all recommendations", "Go through them"])
        self.assertEqual(card["labels"], qs[0]["options"])
        self.assertEqual(len(card["detail"]["behind"]), 6)
        self.assertEqual(card["detail"]["next_cards"], [])

    def test_irreversible_never_behind_accept_all(self):
        items = many(4) + many(4, question="Delete the old rows?")
        for i, it in enumerate(items):
            it["topic"] = "x%d" % i
        card, rec = pushback.compose(self.admitted(items))
        asked = [q for c in [card] + card["detail"]["next_cards"] for q in c["detail"]["questions"]
                 if q["header"] != "More"]
        irreversible = [q for q in asked if not q["reversible"]]
        self.assertEqual(len(irreversible), 4)  # all asked, over two cards
        self.assertFalse(any(not b["reversible"] for b in card["detail"]["behind"]))
        self.assertTrue(all("You decide" not in q["options"] for q in irreversible))

    def test_p2_auto_ruled_and_delegation(self):
        items = self.admitted(many(2) + many(1, severity="P2"))
        items[2]["topic"] = "p2"
        card, rec = pushback.compose(items, delegation_reversible=True)
        self.assertIsNone(card)  # the reversible P1s are delegated, the P2 is auto
        self.assertEqual(len(rec["delegated"]), 2)
        self.assertEqual([r["origin"] for r in rec["auto"]], ["auto"])

    def test_closed_topic_dropped_and_unchanged_anchor_dropped_in_round_two(self):
        card, rec = pushback.compose(self.admitted(many(2)), closed={"t0"})
        self.assertEqual(rec["dropped"], [{"topic": "t0", "why": "closed topic"}])
        card, rec = pushback.compose(self.admitted(many(1)), previous_anchors={"R3": "R3: same"},
                                     anchor_text=lambda a: "R3: same")
        self.assertIsNone(card)
        card, rec = pushback.compose(self.admitted(many(1)), previous_anchors={"R3": "R3: old"},
                                     anchor_text=lambda a: "R3: new")
        self.assertIsNotNone(card)

    def test_rulings_accept_all_go_through_and_unanswered(self):
        card, _ = pushback.compose(self.admitted(many(5)))
        d = card["detail"]
        r, q = pushback.rulings_from(d, {"Q2": "You decide", "Q3": "No cap",
                                         "More": "Accept all recommendations"}, "Cap at 3")
        self.assertEqual([x["origin"] for x in r], ["operator", "delegated", "operator", "accepted", "accepted"])
        self.assertEqual(q, [])
        r, q = pushback.rulings_from(d, {"Q2": "Cap at 3", "Q3": "Cap at 3", "More": "Go through them"},
                                     "Cap at 3")
        self.assertEqual(len(r), 3)
        self.assertEqual(len(q), 1)  # the two behind, on one card
        self.assertEqual(len(q[0]["detail"]["questions"]), 2)
        r, q = pushback.rulings_from(d, {"Q3": "Cap at 3"}, "Cap at 3")  # Q2 and More unanswered
        self.assertEqual([x["header"] for x in q[0]["detail"]["questions"]], ["Q1", "More"])


class Metrics(unittest.TestCase):
    def test_counts(self):
        import tempfile, os
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "challenge-s0.json"), "w") as f:
            json.dump({"asked": ["a", "b"], "demoted": 1, "dropped": [{"topic": "x"}]}, f)
        st = {"rulings": [{"origin": "operator", "answer": "B", "recommended": "A"},
                          {"origin": "operator", "answer": "A", "recommended": "A"},
                          {"origin": "auto"}, {"origin": "delegated", "undone": True}]}
        m = pushback.metrics(d, st)
        self.assertEqual(m, {"asked": 2, "demoted": 1, "dropped": 1, "auto-ruled": 1, "delegated": 1,
                             "accepted": 0, "overridden": 1, "undone": 1})
