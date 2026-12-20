"""Run every consolidated Python suite, preserving each suite's local imports."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    suites = [ROOT / "tests", ROOT / "tools/tests", *sorted((ROOT / "src/fayaaeditor").glob("*/tests"))]
    suites += sorted((ROOT / "templates").glob("*/tools/tests"))
    failed = []
    for suite in suites:
        if not any(suite.glob("test*.py")):
            continue
        print(f"\nChecking {suite.relative_to(ROOT)}", flush=True)
        result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(suite)], cwd=ROOT)
        if result.returncode:
            failed.append(str(suite.relative_to(ROOT)))
    if failed:
        print("Failed suites: " + ", ".join(failed), file=sys.stderr)
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
