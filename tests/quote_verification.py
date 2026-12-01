"""Check the evidence that the scorecard displays from saved provider replies."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import speaking_assessment as scoring


def turn(role, text, start=10000, end=25000, **extra):
    return {"role": role, "text": text, "startMs": start, "endMs": end, **extra}


def scorecard(items, turns=(), windows=()):
    result, valid = scoring.format_result(json.dumps({
        "mode": "audio",
        "criteria": {name: {"score": 6, "evidence": items} for name in scoring.CRITERIA},
    }), candidate_turns=turns, windows=windows)
    if not valid:
        raise AssertionError("Fixture should produce a valid scorecard")
    return json.loads(result)


class QuoteVerification(unittest.TestCase):
    def test_legacy_quotation_keeps_the_source_words_and_punctuation(self):
        source = "It’s very quiet, and we have only little ... two little shops."
        item = {"observation": "The candidate said 'it's very quiet and we have only little, two little shops'.",
                "time": "00:15"}
        card = scorecard([item], [turn("candidate", source)])
        self.assertEqual(card["attribution"], "candidate-transcript")
        self.assertEqual(card["criteria"]["grammar"]["evidence"], [{
            "time": None, "observation": source[:-1], "turnStartMs": 10000, "turnEndMs": 25000,
        }])

    def test_legacy_observation_distinguishes_quotes_from_prompts_and_suggestions(self):
        turns = [turn("examiner", "What kind of place is it?", 0, 10000),
                 turn("candidate", "I take the train. I get there early.")]
        observations = [
            '回答“What kind of place is it?”时，考生说‘I take the train’，建议换成“I get there early”。',
            "Suggested correction: 'I get there early'.",
            "The candidate used 'the train'. They should say 'I get there early'.",
            "The examiner asked 'I get there early' before the response.",
            "题目是‘I get there early’。考生回答时有停顿。",
        ]
        card = scorecard([{"observation": value} for value in observations], turns)
        self.assertEqual([row["observation"] for row in card["criteria"]["grammar"]["evidence"]],
                         ["I take the train"])

    def test_structured_quote_is_authoritative(self):
        turns = [turn("candidate", "I take the train and I get there early.")]
        observation = "The candidate said ‘I get there early’."
        items = [{"observation": observation, "quote": quote}
                 for quote in ("I take the train", "I cross the river", None, "null", "")]
        card = scorecard(items, turns)
        self.assertEqual([row["observation"] for row in card["criteria"]["grammar"]["evidence"]],
                         ["I take the train"])

    def test_only_a_unique_contiguous_quote_in_the_candidate_turn_is_verified(self):
        candidate = turn("candidate", "I didn’t take the train. Both of us went.")
        examiner = turn("examiner", "Did you take the train? Both of us went.", 0, 10000)
        withheld = turn("unknown", "", 26000, 35000, sourceText="Both of us went.")
        repeated = turn("candidate", "Go go go go.")
        cases = [("Did you take the train", [examiner, candidate], None),
                 ("Both of us went", [examiner, candidate], "00:15"),
                 ("Both of us went", [candidate, withheld], None),
                 ("I didn’t take the train", [candidate], "00:25"),
                 ("I didn’t take the train", [candidate], "later"),
                 ("I did not take the train", [candidate], None),
                 ("I didn’t ... the train", [candidate], None),
                 ("the train", [candidate], None),
                 ("go go go", [repeated], None),
                 ("we pay 20 dollars", [turn("candidate", "We pay 2.0 dollars.")], None),
                 ("we need and or options", [turn("candidate", "We need and/or options.")], None)]
        for quote, turns, timestamp in cases:
            with self.subTest(quote=quote, timestamp=timestamp):
                card = scorecard([{"quote": quote, "observation": "Candidate evidence", "time": timestamp}], turns)
                self.assertEqual(card["criteria"]["grammar"]["evidence"], [])

    def test_raw_source_supplies_wording_and_cannot_expand_the_verified_span(self):
        candidate = turn("candidate", "I take the train", sourceText="I TAKE\u00a0the train, and I get there early.")
        items = [{"quote": value, "observation": "Candidate evidence"}
                 for value in ("I take the train", "I get there early")]
        card = scorecard(items, [candidate])
        self.assertEqual([row["observation"] for row in card["criteria"]["grammar"]["evidence"]],
                         ["I TAKE\u00a0the train"])

    def test_shared_microphone_windows_do_not_verify_quotes(self):
        item = {"observation": "The candidate said 'I take the train'.", "quote": "I take the train",
                "time": "00:15"}
        card = scorecard([item], windows=[{"startMs": 10000, "endMs": 25000}])
        self.assertEqual(card["attribution"], "answer-windows")
        self.assertTrue(all(row["score"] == 6 and row["evidence"] == [] for row in card["criteria"].values()))

    def test_legacy_saved_results_keep_scores_without_trusting_their_evidence(self):
        rows = {name: {"score": 6, "evidence": []} for name in scoring.CRITERIA}
        rows["grammar"]["evidence"] = [{"observation": "The candidate said 'I take the train'.", "time": None,
                                        "turnStartMs": 10000, "turnEndMs": 25000}]
        raw = json.dumps({"mode": "audio", "criteria": rows, "attribution": "candidate-transcript"})
        self.assertFalse(scoring.format_result(raw)[1])
        result, valid = scoring.format_result(raw, saved_score_only=True,
                                              candidate_turns=[turn("candidate", "I take the train")])
        self.assertTrue(valid)
        card = json.loads(result)
        self.assertEqual(card["attribution"], "unverified")
        self.assertTrue(all(row["score"] == 6 and row["evidence"] == [] for row in card["criteria"].values()))


class TimestampSyntaxRecovery(unittest.TestCase):
    def make_receipt(self):
        return json.dumps({"mode": "audio", "criteria": {
            criterion: {"score": 5, "evidence": [{"time": None, "quote": "I take the train",
                "observation": 'The candidate said "I take the train"; example JSON: "time": null", next.'}]}
            for criterion in scoring.CRITERIA
        }})

    def test_stray_quote_after_null_time_keeps_all_scores_and_text(self):
        correct = self.make_receipt()
        broken = correct.replace('"time": null,', '"time": null",', 1)
        card, valid = scoring.format_result("```json\n" + broken + "\n```")
        self.assertTrue(valid)
        self.assertEqual([row["score"] for row in json.loads(card)["criteria"].values()], [5, 5, 5, 5])
        self.assertEqual(scoring.assessment_object(broken), json.loads(correct))
        self.assertEqual(scoring.assessment_object(correct), json.loads(correct))

    def test_recovery_requires_one_assessment_and_valid_scores(self):
        correct = self.make_receipt()
        broken = correct.replace('"time": null,', '"time": null",', 1)
        invalid_cases = [broken + "\n" + correct, correct + "\n" + broken, broken + "\n" + broken,
                         broken.replace('"score": 5', '"score": "five"', 1),
                         broken.replace('"score": 5', '"score": 5"', 1),
                         correct.replace('"mode": "audio",', '"time": null", "mode": "audio",', 1),
                         correct.replace('"time": null,', '"time": "00:15", "time": null",', 1),
                         correct.replace('"time": null,', '"time": null",', 2)]
        for case in invalid_cases:
            with self.subTest(case=case[:150]):
                card, valid = scoring.format_result(case)
                self.assertFalse(valid)
                self.assertEqual(json.loads(card)["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
