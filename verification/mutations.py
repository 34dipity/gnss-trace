"""Run one contract mutation per fresh Python process in a private source copy."""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from verification.operators import CASES, EXTERNAL, SUITES

ROOT = Path(__file__).resolve().parents[1]
LIMIT_SECONDS = 20


@dataclass(frozen=True)
class Mutation:
    module: str
    path: Path
    source: str
    description: str


def inventory() -> Iterator[Mutation]:
    paths = [Path("gnss_trace.py"), *sorted(Path("gnss").glob("*.py"))]
    modules = {path.stem: path for path in paths}
    if (
        modules.keys() != CASES.keys() | EXTERNAL.keys()
        or CASES.keys() & EXTERNAL.keys()
    ):
        raise ValueError("Update the mutation scope for changed production modules")
    for module, operators in CASES.items():
        path = modules[module]
        original = path.read_text()
        seen: set[str] = set()
        if not operators:
            raise ValueError(f"Empty mutation group for {module}")
        for before, after in operators:
            if original.count(before) != 1 or before == after:
                raise ValueError(
                    f"Expected a single mutation site in {module}: {before}"
                )
            source = original.replace(before, after)
            if source in seen:
                raise ValueError(f"Repeated mutant in {module}: {before}")
            seen.add(source)
            compile(source, str(path), "exec")
            yield Mutation(module, path, source, f"{module}  {before}  →  {after}")


def files() -> list[Path]:
    return [
        Path("gnss_trace.py"),
        *sorted(Path("gnss").glob("*.py")),
        Path("gnss/style.css"),
        Path("gnss/trace.svg"),
        *sorted(Path("tests").glob("*.py")),
        Path("tests/session.conf"),
    ]


def fingerprint() -> str:
    digest = hashlib.sha256()
    for path in [*files(), *sorted(Path("verification").glob("*.py"))]:
        digest.update(str(path).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def execute(work: Path, pattern: str) -> str:
    # Run the isolated test suite with the current interpreter.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-m", "tests.check", pattern],
        capture_output=True,
        cwd=work,
        text=True,
        timeout=LIMIT_SECONDS,
        check=False,
    )
    output = result.stdout + result.stderr
    if re.search(r"^Ran [1-9]\d* tests? in ", output, re.MULTILINE):
        if result.returncode == 0 and output.rstrip().endswith("OK"):
            return "survived"
        if (
            result.returncode == 1
            and re.search(r"^FAIL: ", output, re.MULTILINE)
            and not re.search(r"^ERROR: ", output, re.MULTILINE)
            and "FAILED (failures=" in output
        ):
            return "killed"
    sys.stderr.write(output[-1800:])
    return "inconclusive"


def campaign(mutants: list[Mutation]) -> bool:
    before = fingerprint()
    sys.stdout.write(
        f"Python {sys.version.split()[0]}, {LIMIT_SECONDS}s per case, "
        f"input SHA-256 {before}\n"
    )
    killed = survived = failed = 0
    with TemporaryDirectory() as temp:
        work = Path(temp)
        for path in files():
            (work / path).parent.mkdir(exist_ok=True)
            shutil.copyfile(path, work / path)
        if execute(work, "test*.py") != "survived":
            raise RuntimeError("The clean baseline failed")
        for mutant in mutants:
            target = work / mutant.path
            target.write_text(mutant.source)
            test = SUITES.get(mutant.module, mutant.module)
            try:
                result = execute(work, f"test_{test}.py")
            except subprocess.TimeoutExpired:
                result = "timeout"
            finally:
                shutil.copyfile(mutant.path, target)
            if result == "killed":
                killed += 1
            else:
                survived += int(result == "survived")
                failed += int(result != "survived")
                sys.stdout.write(f"{result}  {mutant.description}\n")
                sys.stdout.flush()
    if fingerprint() != before:
        raise RuntimeError("Inputs changed during the campaign")
    sys.stdout.write(f"{killed} killed, {survived} survived, {failed} inconclusive\n")
    return killed == len(mutants) and killed > 0


def main() -> bool:
    if Path.cwd() != ROOT:
        raise RuntimeError("Run mutations in the project directory")
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--module", choices=CASES)
    args = parser.parse_args()
    mutants = [m for m in inventory() if args.module in (None, m.module)]
    if args.list:
        for mutant in mutants:
            sys.stdout.write(mutant.description + "\n")
        for module, reason in EXTERNAL.items():
            sys.stdout.write(f"{module}  {reason}\n")
    if args.list or args.check:
        sys.stdout.write(f"{len(mutants)} compiled mutations\n")
        return bool(mutants)
    return campaign(mutants)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
