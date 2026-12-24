"""Run from the measured repo root with the original Rust runner and only the resize cases."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path("benchmarks/rust-peers").resolve()))
import trial

trial.CASES = [("resize", 1), *trial.run.RESIZE_CASES]
out = Path(sys.argv[1])
if "--check" not in sys.argv:
    trial.record(out, None)
    (out / "README.md").write_text(trial.report(out, True))
assert (out / "README.md").read_text() == trial.report(out, True)
print("Verified", out)
