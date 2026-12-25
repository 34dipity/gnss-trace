"""Check the working tree rules, the index, and the recipes in a Git checkout."""

import shutil
import subprocess
import sys
import unittest


def run(name: str, *args: str, paths: str = "") -> tuple[str, str]:
    executable = shutil.which(name)
    if not executable:
        raise FileNotFoundError(f"The repository checks require {name}")
    finished = subprocess.run(  # noqa: S603
        [executable, *args],
        input=paths,
        capture_output=True,
        text=True,
        check=True,
    )
    return finished.stdout, finished.stderr


def git(*args: str, paths: str = "") -> str:
    return run("git", *args, paths=paths)[0]


class RepositoryTests(unittest.TestCase):
    def test_only_linux_needs_desktop_programs_for_the_check(self) -> None:
        _, commands = run("just", "--dry-run", "check")
        desktop = ["dbus-run-session", "desktop-file-validate", "xvfb-run"]
        needed = [program for program in desktop if program in commands]
        self.assertEqual(needed, desktop if sys.platform == "linux" else [])

    def test_recordings_and_maps_are_ignored(self) -> None:
        paths = (
            "track.gpx",
            "local/Track.GPX",
            "logs/receiver.nmea",
            "logs/Receiver.NMA",
            "receiver.ubx",
            "maps/japan.pmtiles",
            "maps/japan.pmtiles.part",
        )
        ignored = git(
            "check-ignore", "--no-index", "--stdin", paths="\n".join(paths) + "\n"
        )
        self.assertCountEqual(ignored.splitlines(), paths)

    def test_index_excludes_ignored_files(self) -> None:
        tracked = git("ls-files", "--cached", "--ignored", "--exclude-from=.gitignore")
        self.assertFalse(bool(tracked), "Remove ignored files from the Git index")
