"""Small corruption tests for the benchmark report. No native build needed."""
import csv
from pathlib import Path
import tempfile
import unittest

import run


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = Path(self.folder.name)
        cases = [("json", 1), ("mixed", 2)]
        self.meta = {"cases": cases, "seed": 42, "rounds": 8, "schema": 2}
        self.rows = []
        for r, (name, n), pos, a in run.schedule(cases, 8, 42):
            self.rows.append(dict(case=name, threads=n, round=r, order=pos, allocator=a,
                                  elapsed_ns=200, operations=10, checksum=123))

    def verify(self):
        with (self.out / "raw.csv").open("w", newline="") as raw:
            writer = csv.DictWriter(raw, run.KEYS)
            writer.writeheader()
            writer.writerows(self.rows)
        return run.measurements(self.out, self.meta)

    def test_balanced_crossover(self):
        groups = self.verify()
        for samples in groups.values():
            self.assertEqual(sorted(s["order"] for s in samples), [1, 1, 2, 2, 3, 3, 4, 4])

    def test_disagreement_fails(self):
        row = next(r for r in self.rows if r["case"] == "json")
        for key in ("checksum", "operations", "elapsed_ns", "order"):
            original = row[key]
            row[key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify()
            row[key] = original

    def test_duplicate_or_missing_row_fails(self):
        self.rows[1] = self.rows[0]
        with self.assertRaises(ValueError):
            self.verify()
        self.rows.pop(0)
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
