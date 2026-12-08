"""Build the Lambda code bundle in infra/build/lambda (one bundle, two handlers). Works on Windows, macOS, Linux.

    python scripts/build_lambda.py

Installs Linux x86_64 wheels for the Lambda Python runtime (no Docker needed), then copies the skills and
postmortems the copilot reads at run time.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "infra" / "build" / "lambda"
PYTHON_VERSION = "3.12"  # keep in step with lambda_.Runtime in infra/rootsense_stack.py


def pip(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", *args], check=True)


def main() -> int:
    shutil.rmtree(OUT, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        pip("wheel", "--no-deps", "-q", "-w", tmp, str(ROOT))
        wheel = next(Path(tmp).glob("rootsense-*.whl"))
        # boto3 ships with the runtime, but langgraph-checkpoint-aws may want a newer one, so it stays bundled.
        pip(
            "install", "-q", "--target", str(OUT),
            "--platform", "manylinux2014_x86_64", "--implementation", "cp",
            "--python-version", PYTHON_VERSION, "--only-binary=:all:",
            f"rootsense[aws,lambda] @ {wheel.as_uri()}",
        )  # fmt: skip
    for name in ("skills", "data"):
        shutil.copytree(ROOT / name, OUT / name)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"Lambda bundle: {OUT} ({size:.0f} MB unzipped; the Lambda limit is 250 MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
