"""A reviewed alias can join old rows; new source coverage must not fabricate a sitting."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from seasonal_merge import merge_catalogues


class CatalogueTest(unittest.TestCase):
    def test_original_preference_and_independent_child_provenance(self):
        exam = {"source":"Field report", "region":"Centre A", "date":"2026-10-14", "dateKind":"exam", "url":"u"}
        listing = {"source":"Season list", "date":"2026-09-21", "region":"Mainland China", "dateKind":"updated", "url":"s"}
        bank = {"source":{"url":"studio"}, "cards":[], "part1":[
            {"topic":"Schools", "questions":["Do you attend school?", "What do you study?"]},
            {"topic":"Attending school", "report":"x", "evidence":[exam],
             "questions":["Are you at school?", "Where are your classes?"]}]}
        alias = "sha256:" + sha256("Schools".encode()).hexdigest()
        overlay = {"sources":{"field":exam, "list":listing}, "entries":[
            {"part":1,"title":"School attendance", "aliases":[alias,"Attending school"], "sources":["field","list"],
             "questions":[{"text":"Are you at school?","aliases":["Do you attend school?"],"sources":["field"]},
                          {"text":"What subjects are offered?","sources":["list"]}]},
            {"part":2,"title":"A school you remember","sources":["list"]}]}
        audit = []
        merge_catalogues(bank, [overlay], audit)
        topic, = bank["part1"]
        self.assertEqual(topic["topic"],"Schools")
        self.assertEqual(topic["pools"],["studio","china"])
        self.assertEqual(topic["questions"],["Do you attend school?","What do you study?","Where are your classes?","What subjects are offered?"])
        self.assertEqual(topic["evidence"].count(exam),1)
        child = topic["questionEvidence"]
        self.assertIn(exam,child["Do you attend school?"])
        self.assertNotIn(exam,child["What do you study?"])
        self.assertEqual(child["Where are your classes?"][0]["dateKind"],"practice")
        self.assertEqual(bank["cards"][0]["discussion"],[])
        self.assertEqual([a["text"] for a in audit if a["added"]],["What subjects are offered?","A school you remember"])

    def test_part_and_qualifier_isolation(self):
        bank = {"source":{},"cards":[],"part1":[]}
        source = {"dateKind":"season","source":"Index"}
        overlay = {"sources":{"index":source}, "entries":[
            {"part":p,"title":t,"sources":["index"]} for p,t in
            [(1,"Public parks"),(2,"Public parks"),(2,"A park you hope to visit")]]}
        merge_catalogues(bank,[overlay])
        self.assertEqual((len(bank["part1"]),len(bank["cards"])),(1,2))


if __name__ == "__main__":
    unittest.main()
