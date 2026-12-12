import json
import tempfile
import unittest
from pathlib import Path

from elabsds import benchmark, demo, documents, names, synonyms
from elabsds.matching import Matcher, Resource


def doc(name, cas=(), product="", use=""):
    return documents.Document(Path(f"{name}.pdf"), "x", set(cas), product, use)


def res(id, title, cas=()):
    return Resource(id, title, set(cas), set())


class Names(unittest.TestCase):
    def test_cas_checksum_finds_typos(self):
        self.assertTrue(names.is_valid_cas("546-68-9"))
        self.assertFalse(names.is_valid_cas("564-68-9"))   # swapped digits
        self.assertFalse(names.is_valid_cas("116-76-3"))   # 1116-76-3 without its first digit
        self.assertEqual(names.find_cas("a_67-64-1_b, phone 12-34-5"), {"67-64-1"})

    def test_key(self):
        self.assertEqual(names.key("Ölsäure de"), "OELSAEURE")
        self.assertEqual(names.key("Iron(III)-chloride SDS en"), "IRONIIICHLORIDE")

    def test_qualifiers(self):
        self.assertEqual(names.qualifiers("Ethanol 70 %"), names.qualifiers("Ethanol 70,0%"))
        self.assertNotEqual(names.qualifiers("(+)-Camphor"), names.qualifiers("(-)-Camphor"))

    def test_abbreviation_in_title_but_not_oxidation_state(self):
        self.assertIn("DMSO", names.title_names("DIMETHYL SULFOXIDE (DMSO)"))
        self.assertEqual(names.title_names("IRON(III) CHLORIDE"), {"IRONIIICHLORIDE"})

    def test_builtin_synonyms_have_valid_cas_and_are_unique(self):
        seen = {}
        for cas, values in synonyms.load().items():
            self.assertTrue(names.is_valid_cas(cas), cas)
            for k in {names.key(v) for v in values}:
                self.assertNotIn(k, seen)
                seen[k] = cas


class Decisions(unittest.TestCase):
    def decide(self, document, *resources, table=None):
        return [(m.decision, m.resource.id if m.resource else None) for m in Matcher(list(resources), table).match(document)]

    def test_name_and_cas(self):
        self.assertEqual(self.decide(doc("Acetone", ["67-64-1"]), res(1, "ACETONE", ["67-64-1"])), [("approve", 1)])

    def test_name_alone_is_not_enough(self):
        self.assertEqual(self.decide(doc("Acetone"), res(1, "ACETONE")), [("review", 1)])

    def test_cas_conflict(self):
        self.assertEqual(self.decide(doc("Toluene", ["1330-20-7"]), res(1, "TOLUENE", ["108-88-3"])), [("review", 1)])

    def test_ethanol_is_not_found_inside_methanol(self):
        for d in (doc("Ethanol", product="Methanol"), doc("Ethanol", use="solvent Methanol")):
            self.assertEqual(self.decide(d, res(1, "ETHANOL")), [("review", 1)])

    def test_hydrate_is_a_different_substance(self):
        d = doc("Iron(III) chloride", use="synthesis Iron(III) chloride hexahydrate")
        self.assertEqual(self.decide(d, res(1, "IRON(III) CHLORIDE")), [("review", 1)])

    def test_concentration_must_agree(self):
        d = doc("Ethanol 70%", ["64-17-5"])
        self.assertEqual(self.decide(d, res(1, "ETHANOL", ["64-17-5"]), res(2, "ETHANOL 70%", ["64-17-5"])),
                         [("review", 1), ("approve", 2)])

    def test_mixture_goes_to_review(self):
        d = doc("Ethanol cleaner", ["64-17-5", "67-63-0"])
        self.assertEqual(self.decide(d, res(1, "ETHANOL", ["64-17-5"])), [("review", 1)])

    def test_synonym_needs_confirmation_too(self):
        r, table = res(1, "GLYCEROL", ["56-81-5"]), synonyms.load()
        self.assertEqual(self.decide(doc("Glycerin", product="Glycerin"), r, table=table), [("approve", 1)])
        self.assertEqual(self.decide(doc("Glycerin"), r, table=table), [("review", 1)])

    def test_ambiguous_synonym(self):
        table = {"67-64-1": ["Solvent X"], "64-17-5": ["Solvent X"]}
        d = doc("Solvent X", ["67-64-1"])
        got = self.decide(d, res(1, "ACETONE", ["67-64-1"]), res(2, "ETHANOL", ["64-17-5"]), table=table)
        self.assertEqual(got, [("review", 1), ("review", 2)])

    def test_fuzzy_is_only_a_suggestion(self):
        self.assertEqual(self.decide(doc("Acetonne"), res(1, "ACETONE")), [("review", 1)])
        self.assertEqual(self.decide(doc("Zinc oxide"), res(1, "ACETONE")), [("none", None)])


class SampleAccuracy(unittest.TestCase):
    def test_no_wrong_pair_is_approved(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = documents.scan(demo.write_samples(Path(tmp)))
            self.assertEqual(len(docs), len(demo.DOCS))
            labels = benchmark.read_labels(Path(tmp) / "labels.csv")
            resources = [Resource.from_api(i) for i in demo.items()]
            self.assertEqual([r.id for r in resources if r.invalid_cas], [15])
            results = {r["method"]: r for r in benchmark.evaluate(docs, resources, synonyms.load(), labels)}
        self.assertEqual(results["rules with synonyms"]["wrong"], 0)
        self.assertGreater(results["rules with synonyms"]["recall"], results["rules without synonyms"]["recall"])

    def test_damaged_pdf_never_gets_approved(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "Acetone.pdf"
            f.write_bytes(b"not a pdf")
            d = documents.read_document(f)
            self.assertFalse(d.readable)
            self.assertEqual(Matcher([res(1, "ACETONE", ["67-64-1"])]).match(d)[0].decision, "review")

    def test_template_and_unlabelled_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "l.csv"
            self.assertEqual(benchmark.write_template([doc("a"), doc("b")], out, 200), 2)
            self.assertEqual(benchmark.read_labels(out), {})

    def test_wilson(self):
        low, high = benchmark.wilson(20, 20)
        self.assertAlmostEqual(low, 0.839, places=3)
        self.assertAlmostEqual(high, 1.0)


class PubChem(unittest.TestCase):
    def test_only_cas_numbers_are_sent_and_results_cached(self):
        class Reply:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"InformationList": {"Information": [{"Synonym": ["Propan-2-on"]}]}}

        class Session:
            urls = []

            def get(self, url, timeout):
                self.urls.append(url)
                return Reply()

        with tempfile.TemporaryDirectory() as tmp:
            cache, s = Path(tmp) / "c.json", Session()
            self.assertEqual(synonyms.fetch({"67-64-1"}, cache, s, pause=0), (1, []))
            synonyms.fetch({"67-64-1"}, cache, s, pause=0)
            self.assertEqual(s.urls, [synonyms.PUBCHEM.format(cas="67-64-1")])
            self.assertIn("Propan-2-on", synonyms.load(cache)["67-64-1"])
            self.assertEqual(json.loads(cache.read_text(encoding="utf-8")), {"67-64-1": ["Propan-2-on"]})


if __name__ == "__main__":
    unittest.main()
