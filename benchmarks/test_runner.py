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

    def add_case(self, pair, **payload):
        self.meta["cases"] = [pair]
        self.rows = [dict(case=case, threads=n, round=r, order=pos, allocator=a, **payload)
                     for r, (case, n), pos, a in run.schedule([pair], 8, 42)]

    def test_require_complete_latency_distribution(self):
        self.add_case(("latency", 4), elapsed_ns=300, operations=10,
                      p50_ns=0, p95_ns=1, p99_ns=2, p999_ns=5)
        self.verify()
        for value in [1, None]:
            self.rows[0]["p999_ns"] = value
            with self.assertRaises(ValueError):
                self.verify()

    def test_require_payload_and_all_memory_samples(self):
        self.meta["os"] = "Darwin"
        self.add_case(("large-wave", 4), requested=256 << 20, kept=0,
                      **{prefix + k: 123 for k in run.POINTS for prefix in ("", "fp_")})
        self.verify()
        for k in ("requested", "fp_final", "idle"):
            original = self.rows[0][k]
            self.rows[0][k] = 0
            with self.assertRaises(ValueError):
                self.verify()
            self.rows[0][k] = original

    def test_detect_changed_recording(self):
        self.meta["raw_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            self.verify()

    def test_duplicate_or_missing_row_fails(self):
        self.rows[1] = self.rows[0]
        with self.assertRaises(ValueError):
            self.verify()
        self.rows.pop(0)
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
