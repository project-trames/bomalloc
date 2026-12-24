"""Small corruption tests for the benchmark report. No native build needed."""
import csv
from pathlib import Path
import tempfile
import unittest

import lab
import run
from experiments import evidence, mapping, span
import summary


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

    def test_extended_balanced_crossover_and_integrity(self):
        self.meta.update(allocators=run.EXTENDED, rounds=6,
                         archives={k: v[1] for k, v in run.PEERS.items()})
        self.rows = [dict(case=c, threads=n, round=r, order=i, allocator=a,
                          operations=10, elapsed_ns=200, checksum=123)
                     for r, (c, n), i, a in run.schedule(self.meta["cases"], 6, 42, run.EXTENDED)]
        groups = self.verify()
        self.assertEqual(len(groups), 12)
        for samples in groups.values():
            self.assertEqual(sorted(s["order"] for s in samples), list(range(1, 7)))
        for name in ("sn", "rp"):
            row = next(r for r in self.rows if r["allocator"] == name and r["case"] == "json")
            row["checksum"] += 1
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                self.verify()
            row["checksum"] -= 1
        self.meta["archives"].clear()
        with self.assertRaisesRegex(ValueError, "extended sources"):
            self.verify()

    def test_reject_unverified_allocator_archive(self):
        name = next(iter(run.PEERS))
        (self.out / (name + ".tar.gz")).write_bytes(b"not an upstream release")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            run.prepare_peers(self.out, self.out)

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


class LabTests(unittest.TestCase):
    def test_comparison_boundaries_and_worker_counts(self):
        rows = [{"ratios": [v, 1.0]} for v in [0.95, 0.94, 1.05, 1.06, 1.1]]
        self.assertEqual(summary.counts(rows, 0), "2 / 2 / 1")
        self.assertEqual(summary.counts(rows, 1), "0 / 5 / 0")

    def test_independent_recording_has_same_work_and_distinct_samples(self):
        earlier = dict.fromkeys(("source_sha256", "runner_sha256", "seed", "rounds",
                                 "scale", "sqlite", "work", "os", "arch", "cpu", "cpus",
                                 "os_release", "page_bytes", "rustc", "rustflags", "binary_sha256"), "same")
        earlier.update(started_utc="01", raw_sha256="first")
        later = dict(earlier, started_utc="02", raw_sha256="second")
        evidence.compare_recordings(earlier, later)
        for change in (dict(work="different"), dict(binary_sha256="different"),
                       dict(raw_sha256="first"), dict(started_utc="00")):
            with self.assertRaises(ValueError):
                evidence.compare_recordings(earlier, dict(later, **change))

    def test_wide_decline_is_not_a_timing(self):
        row = dict(group="wide", case="16384", bytes=16 << 30, alloc_ns=400, status="declined")
        span.validate(row, "Linux")
        with self.assertRaises(ValueError):
            span.validate(dict(row, cycle_ns=400), "Linux")
        self.assertEqual(evidence.address([row]), {"ok": 0})
        timed = dict(row, status="ok", alloc_ns=1000, touch_ns=2000, free_ns=3000,
                     cycle_ns=6000, read_ns=1200, reads=100,
                     points={"before": {"rss": 1024}, "full": {"rss": 1024 + 2**20}})
        self.assertEqual(evidence.address([row, timed]), {
            "ok": 1, "cycle": 6, "mad": 0, "alloc": 1, "touch": 2,
            "free": 3, "read": 12, "rss": 1,
        })

    def test_spread_requires_high_bits_and_exact_capacity(self):
        point = dict(rss=65536, footprint=0)
        row = dict(group="spread", case="1048576", mode="1048576", status="ok", span=1 << 40,
                   object_span=(1 << 40) - (1 << 20), bytes=1 << 20, segments=64, workers=4,
                   active_bytes=128 << 20, objects=64, reads=262144, checksum=4456448,
                   cycle_ns=16, map_ns=30, fill_ns=10, read_ns=65, free_ns=4, refill_ns=12,
                   collect_ns=5, unmap_ns=24,
                   split_free_ns=3, alloc_only_ns=8, write_only_ns=6,
                   points={k: point for k in ("before", "prepared", "full", "released")})
        span.validate(row, "Linux")
        for field in ("span", "object_span", "active_bytes", "checksum", "cycle_ns"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                span.validate(dict(row, **{field: 1 << 31}), "Linux")

    def test_spread_distinguishes_per_object_and_per_process_units(self):
        point = {"rss": 2**20}
        a = dict(group="spread", status="ok", objects=100, reads=1000,
                 fill_ns=500, free_ns=300, refill_ns=400, cycle_ns=700, read_ns=5000,
                 alloc_only_ns=100, write_only_ns=200, map_ns=4000,
                 collect_ns=3000, unmap_ns=1000, points={"before": point, "prepared": point})
        t = evidence.address([a, dict(a, alloc_only_ns=300)])
        self.assertEqual((t["cycle"], t["alloc_only"], t["read"], t["alloc_mad"]), (7, 2, 5, 50))
        self.assertEqual((t["map"], t["collect"], t["unmap"]), (4, 3, 1))

    def test_address_change_pairs_by_round_and_excludes_missing_endpoints(self):
        def series(i, n):
            return dict(case="64", round=i, status="ok", objects=100, reads=100,
                        map_ns=n, cycle_ns=n, alloc_only_ns=n, read_ns=n, unmap_ns=n)

        a = [series(1, 10), series(2, 40), series(3, 8), series(4, 12)]
        b = [series(2, 40), series(1, 20), series(3, 4), dict(round=4, status="unavailable")]
        paired = evidence.endpoints(a, b)
        self.assertEqual(paired["ok"], 3)
        self.assertEqual(paired["cycle"], [-25, 0, 50])
        with self.assertRaisesRegex(ValueError, "different work"):
            evidence.endpoints(a, [dict(b[0], objects=200)] + b[1:])
        with self.assertRaisesRegex(ValueError, "unmatched rounds"):
            evidence.endpoints(a, b[:-1])

    def test_density_does_not_count_every_page_as_a_write(self):
        n = 32 * 63 * 512
        touched = 5 * 63 * 512 + 27 * 63
        point = dict(reserved=0, rss=32768, thp=0)
        row = dict(group="mapping", case="64/fade", operations=n, writes=touched,
                   checksum=n+touched, elapsed_ns=11, free_ns=8, combined_ns=19,
                   points=dict(before=point, full=dict(point, reserved=64 << 20),
                               freed=point, final=point))
        mapping.validate(row)
        for change in (dict(writes=n), dict(combined_ns=11), dict(counts=True),
                       dict(points=dict(row["points"], full=dict(point, reserved=2 << 20)))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                mapping.validate(dict(row, **change))

    def test_four_mebibyte_regions_account_for_prefixes_and_density(self):
        n, writes = 28, 4 * (1024 + 6 * 4)
        point = dict(reserved=0, rss=32768, thp=0)
        row = dict(group="regions", case="4194304/fade", operations=n, writes=writes,
                   checksum=n+writes, elapsed_ns=7, free_ns=2, combined_ns=9,
                   points=dict(before=point, full=dict(point, reserved=126 << 20),
                               freed=dict(point, reserved=504 * 65536), final=point))
        mapping.validate(row)
        for change in (dict(operations=32), dict(writes=28 * 1024), dict(case="4194304/late"),
                       dict(points=dict(row["points"], full=dict(point, reserved=112 << 20)))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                mapping.validate(dict(row, **change))

    def test_mapping_rotation(self):
        order = {}
        for _, group, case, pos, mode in lab.schedule(mapping.PLAN, 12, lab.SEED):
            order.setdefault((group, case, mode), []).append(pos)
        for (group, _, _), positions in order.items():
            n = len(mapping.PLAN[group][0])
            self.assertEqual(sorted(positions), sorted(list(range(1, n + 1)) * (12 // n)))

    def test_lab_rotation(self):
        order = {}
        for _, group, case, pos, mode in lab.schedule(lab.GROUPS, 12, lab.SEED):
            order.setdefault((group, case, mode), []).append(pos)
        for (group, _, _), positions in order.items():
            count = len(lab.GROUPS[group][0])
            self.assertEqual(sorted(positions), sorted(list(range(1, count+1)) * (12//count)))

    def test_publication_and_control_accounting(self):
        row = dict(group="order", mode="batched", case="4", operations=64, counts=True,
                   counters=dict(pending=64, published=16, peak=4, released=0, drained=64))
        lab.validate(row)
        for key, val in (("peak", 17), ("pending", 63), ("drained", 63),
                         ("released", 1), ("published", 0)):
            bad = dict(row, counters={**row["counters"], key:val})
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.validate(bad)
        with self.assertRaises(ValueError):
            lab.validate(dict(row, group="packets", mode="channel"))

    def test_payload_and_reissue_checks(self):
        row = dict(group="layout", mode="abi", case="mixed", operations=1,
                   trace="a", counts=True, sizes=[dict(n=4096, stride=4096, allocs=1, frees=1)])
        with self.assertRaises(ValueError):
            lab.validate(row)
        lab.validate(dict(row, mode="raw"))
        with self.assertRaises(ValueError):
            lab.validate(dict(group="remote", mode="default", case="1", operations=1,
                              counts=False, elapsed_ns=2, combined_ns=2, refill_ns=5))


if __name__ == "__main__":
    unittest.main()
