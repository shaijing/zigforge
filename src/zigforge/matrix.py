"""Plan wheel builds and delegate each isolated PEP 517 invocation to uv."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .abi import NATIVE
from .interpreter import Interpreter, discover, select
from .targets import ALL_TARGETS, parse_target


@dataclass(frozen=True)
class Job:
    python: Interpreter
    target: str

    def __str__(self):
        return f"CPython {self.python.label} / {self.target}"


def plan(project, *, requests, targets, find, dry_run, policy=None):
    policy = policy or getattr(project.config, "abi", NATIVE)
    platforms = {}
    requested = targets or [project.config.base.get("target", "native")]
    explicit = {parse_target(name).wheel for name in requested if name != "all"}
    for name in requested:
        for target in ALL_TARGETS if name == "all" else [name]:
            spec = parse_target(target)
            platforms.setdefault(spec.wheel, (target, spec))
    requires = project.metadata.requires_python
    interpreters = {}
    if find:
        candidates = discover(requires)
    else:
        candidates = [
            select(req, requires, dry_run=dry_run)
            for req in dict.fromkeys(requests or [sys.executable])
        ]
    for python in candidates:
        if not policy.supports(python.version.minor, python.threaded):
            if find:
                continue
            raise ValueError(f"CPython {python.label} is incompatible with {policy.name}")
        previous = interpreters.setdefault(python.label, python)
        if not policy.minimum and previous.version != python.version:
            raise ValueError(
                f"{previous.version} and {python.version} would produce the same CPython {python.label} wheel"
            )

    jobs = []
    # A stable ABI has just one output filename per platform.
    planned = set()
    candidates = list(interpreters.values())
    if policy.minimum:
        candidates.sort(key=lambda python: python.threaded)
    for python in candidates:
        for target, spec in platforms.values():
            if policy.minimum and spec.wheel in planned:
                continue
            if not spec.supports((python.version.major, python.version.minor)):
                if (
                    find
                    or spec.wheel not in explicit
                    or (
                        policy.minimum
                        and any(
                            spec.supports((p.version.major, p.version.minor)) and not p.threaded
                            for p in candidates
                        )
                    )
                ):
                    print(
                        f"Skipping CPython {python.label} / {target} (requires 3.11+)",
                        file=sys.stderr,
                    )
                    continue
                raise ValueError("Windows ARM64 requires CPython 3.11 or later")
            if python.threaded and spec.cross:
                if not find:
                    raise ValueError(
                        f"Free-threaded CPython {python.label} cannot cross-compile for {target}"
                    )
                print(f"Skipping CPython {python.label} / {target} (native only)", file=sys.stderr)
                continue
            jobs.append(Job(python, target))
            planned.add(spec.wheel)
    if not jobs:
        raise ValueError("No compatible Python and target combinations")
    return jobs


def _build(job, settings, directory):
    command = [
        "uv",
        "build",
        "--wheel",
        "--python",
        job.python.request,
        "--out-dir",
        str(directory),
    ]
    for key, value in {**settings, "target": job.target}.items():
        command.extend(["-C", f"{key}={value}"])
    subprocess.run(command, check=True, stdout=sys.stderr)
    wheels = list(directory.glob("*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"Expected one wheel, found {len(wheels)}")
    return wheels[0]


def build_matrix(jobs, settings, output: Path, workers: int, *, dry_run=False):
    workers = min(workers, len(jobs))
    print(f"{len(jobs)} wheel(s), up to {workers} concurrent build(s)", flush=True)
    for job in jobs:
        print(f"  {job}", flush=True)
    if dry_run:
        return []
    output.mkdir(parents=True, exist_ok=True)
    # Stage separately so no job can replace another job's wheel, even on failure.
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        results = {}
        errors = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_build, job, settings, Path(tmp) / str(i)): job
                for i, job in enumerate(jobs)
            }
            for future in as_completed(futures):
                job = futures[future]
                try:
                    wheel = future.result()
                except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
                    errors.append(f"{job}: {exc}")
                    continue
                if wheel.name in results:
                    errors.append(f"Duplicate output for {job}: {wheel.name}")
                results[wheel.name] = wheel
        if errors:
            raise RuntimeError("Matrix build failed\n" + "\n".join(errors))
        for name, wheel in sorted(results.items()):
            os.replace(wheel, output / name)
            print(output / name)
        return [output / name for name in sorted(results)]
