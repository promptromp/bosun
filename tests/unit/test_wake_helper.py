"""The wake helper: templates/bosun-wake's own argument check (only through --check, which runs nothing) and
lib/wake_helper.py (where it goes, the sudoers rule, the ownership check, doctor's line)."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import wake_helper as wh


ROOT = Path(__file__).resolve().parents[2]


HELPER = ROOT / "templates" / "bosun-wake"
PMSET = "/usr/bin/pmset"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    """The repository's helper, as any user would run it: never as root here, so it can run no pmset."""
    return subprocess.run(
        [str(HELPER), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False
    )


@pytest.mark.parametrize(
    ("days", "time"),
    [
        ("MTWRF", "08:01:00"),
        ("MTWRFSU", "23:59:00"),
        ("U", "00:00:00"),
        ("SU", "19:30:00"),
        ("RFM", "12:00:00"),  # any order: bosun's own check takes it
    ],
)
def test_check_takes_what_bosun_makes_and_says_the_pmset_command(days: str, time: str) -> None:
    done = run("--check", days, time)
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{PMSET} repeat wakeorpoweron {days} {time}\n",
        "",
    )


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (("MTWRFSUM", "08:01:00"), "days"),  # eight letters
        (("MM", "08:01:00"), "days"),  # a letter twice
        (("mtwrf", "08:01:00"), "days"),  # lower case
        (("MTWXF", "08:01:00"), "days"),  # not pmset's
        (("", "08:01:00"), "days"),  # none
        (("M F", "08:01:00"), "days"),  # a space
        (("MTWRF\n", "08:01:00"), "days"),  # a newline
        (("MTWRF;", "08:01:00"), "days"),
        (("-x", "08:01:00"), "days"),  # an option
        (("*", "08:01:00"), "days"),  # a glob is a character like any other
        (("MTWRF", "24:00:00"), "time"),
        (("MTWRF", "7:00:00"), "time"),  # one digit
        (("MTWRF", "08:01"), "time"),  # no seconds
        (("MTWRF", "08:01:30"), "time"),  # seconds bosun never makes
        (("MTWRF", "08:60:00"), "time"),
        (("MTWRF", "08:01:00\n"), "time"),
        (("MTWRF", "08:01:00;id"), "time"),
        (("MTWRF", "08:01:00", "sleep"), "takes"),  # an extra argument
        (("MTWRF",), "takes"),
        ((), "takes"),
        (("-x",), "takes"),
        (("--check",), "takes"),
        (("repeat", "wakeorpoweron", "MTWRF", "08:01:00"), "takes"),  # pmset's own words are not its
        (("repeat", "cancel"), "days"),  # no cancel: two words, but not days and a time
    ],
)
def test_check_refuses_anything_else_in_one_line(args: tuple[str, ...], why: str) -> None:
    for argv in (("--check", *args), args):
        done = run(*argv)
        assert done.returncode == 2
        assert done.stdout == ""
        assert done.stderr.count("\n") == 1 and done.stderr.startswith("bosun-wake: ")
        assert why in done.stderr


def test_without_root_it_runs_nothing_but_the_check() -> None:
    assert os.getuid() != 0, "the tests never run as root"
    done = run("MTWRF", "08:01:00")
    assert (done.returncode, done.stdout) == (2, "")
    assert "only as root" in done.stderr


def test_the_check_is_only_ever_the_first_argument() -> None:
    assert "takes" in run("--check", "--check", "MTWRF", "08:01:00").stderr
    assert "days" in run("MTWRF", "--check").stderr or "time" in run("MTWRF", "--check").stderr


def test_it_sets_its_own_path_and_locale_and_runs_pmset_by_its_full_path() -> None:
    text = HELPER.read_text()
    assert text.startswith("#!/bin/sh\n")
    assert "\nPATH=/usr/bin:/bin\n" in text and "\nLC_ALL=C\n" in text
    assert '\nexec "$PMSET" repeat wakeorpoweron "$1" "$2"\n' in text
    assert "PMSET=/usr/bin/pmset" in text
    assert os.access(HELPER, os.X_OK)


def shifted(start: str, minutes: int) -> str:
    """lib/common.sh's shift_time, then the :00 wake_args_for adds."""
    hours, mins = (int(part) for part in start.split(":"))
    total = (hours * 60 + mins + minutes + 1440) % 1440
    return f"{total // 60:02d}:{total % 60:02d}:00"


@pytest.mark.parametrize(("start", "delay"), [("08:00", 1), ("23:59", 1), ("00:00", -5), ("09:30", 0)])
def test_it_takes_every_wake_bosun_makes(start: str, delay: int) -> None:
    assert run("--check", "MTWRFSU", shifted(start, delay)).returncode == 0


def test_paths_are_root_files_and_a_test_root_moves_both() -> None:
    assert wh.paths({}) == wh.Paths(wh.HELPER, wh.RULE, 0, "/")
    moved = wh.paths({wh.TEST_ROOT: "/scratch/t"})
    assert (moved.helper, moved.rule, moved.owner, moved.top) == (
        "/scratch/t" + wh.HELPER,
        "/scratch/t" + wh.RULE,
        os.getuid(),
        "/scratch/t",
    )


def test_the_shell_names_the_same_paths() -> None:
    common = (ROOT / "lib" / "common.sh").read_text()
    assert f'WAKE_HELPER="${{BOSUN_TEST_WAKE_ROOT:-}}{wh.HELPER}"' in common
    assert f'WAKE_RULE="${{BOSUN_TEST_WAKE_ROOT:-}}{wh.RULE}"' in common


def test_the_rule_lets_one_user_run_exactly_the_helper_with_no_password() -> None:
    text = wh.rule(501, wh.HELPER)
    rules = [line for line in text.splitlines() if not re.match(r"#\D", line)]
    assert rules == [f"#501 ALL=(root) NOPASSWD: {wh.HELPER}"]
    assert text.endswith("\n")


@pytest.mark.parametrize(
    "helper", ["/a b/bosun-wake", "/a,b", "relative", "/a:b", "/a=b", "/a\\b", "/a\nALL"]
)
def test_the_rule_refuses_a_path_sudoers_would_read_otherwise(helper: str) -> None:
    with pytest.raises(ValueError):
        wh.rule(501, helper)


def test_the_rule_refuses_a_negative_user() -> None:
    with pytest.raises(ValueError):
        wh.rule(-1, wh.HELPER)


def resolve(path: str) -> str:
    return path.replace("/etc", "/private/etc", 1) if path.startswith("/etc") else path


def stat_from(table: dict[str, tuple[int, int]]) -> wh.StatOf:
    """A stat of each path in <table>: (uid, mode); as lstat, a link on the way (not the last) is followed."""

    def stat_of(path: str) -> os.stat_result | None:
        path = path if path in table else resolve(path)
        if path not in table:
            return None
        uid, mode = table[path]
        return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))

    return stat_of


DIR, FILE, LINK = stat.S_IFDIR, stat.S_IFREG, stat.S_IFLNK
SAFE = {
    "/": (0, DIR | 0o755),
    "/Library": (0, DIR | 0o755),
    "/Library/PrivilegedHelperTools": (0, DIR | 0o1755),
    wh.HELPER: (0, FILE | 0o755),
    "/etc": (0, LINK | 0o755),
    "/private": (0, DIR | 0o755),
    "/private/etc": (0, DIR | 0o755),
    "/private/etc/sudoers.d": (0, DIR | 0o755),
    "/private/etc/sudoers.d/bosun-wake": (0, FILE | 0o440),
}


def problems(path: str, table: dict[str, tuple[int, int]]) -> list[str]:
    return wh.problems(path, 0, "/", stat_from(table), resolve)


def test_root_files_in_root_folders_are_safe_through_a_root_link() -> None:
    assert problems(wh.HELPER, SAFE) == []
    assert problems("/private/etc/sudoers.d/bosun-wake", SAFE) == []
    assert problems("/etc", SAFE) == []  # the link, and where it leads


@pytest.mark.parametrize(
    ("change", "found"),
    [
        ({"/Library/PrivilegedHelperTools": (501, DIR | 0o755)}, "is owned by user 501, not root"),
        ({"/Library": (0, DIR | 0o775)}, "/Library can be written by its group or others"),
        ({wh.HELPER: (0, FILE | 0o757)}, "can be written by its group or others"),
        ({wh.HELPER: (501, LINK | 0o755)}, "is owned by user 501"),  # a link of someone else's
    ],
)
def test_anything_another_user_could_change_is_named(change: dict[str, tuple[int, int]], found: str) -> None:
    said = problems(wh.HELPER, {**SAFE, **change})
    assert len(said) == 1 and found in said[0]


def test_a_root_link_to_a_folder_of_a_user_is_not_safe() -> None:
    table = {**SAFE, "/etc": (0, LINK | 0o755), "/private/etc": (501, DIR | 0o755)}
    assert problems("/etc/sudoers.d", table) == ["/private/etc is owned by user 501, not root"]


def test_a_missing_folder_is_named() -> None:
    assert problems("/usr/local/libexec/bosun-wake", SAFE) == [
        "/usr/local/libexec/bosun-wake is not there",
        "/usr/local/libexec is not there",
        "/usr/local is not there",
        "/usr is not there",
    ]


def test_the_check_stops_at_a_test_root(tmp_path: Path) -> None:
    folder = tmp_path / "Library"
    folder.mkdir()
    folder.chmod(0o755)
    assert wh.problems(str(folder), os.getuid(), str(tmp_path)) == []


def test_a_folder_not_there_yet_is_checked_where_it_would_be_made(tmp_path: Path) -> None:
    (tmp_path / "Library").mkdir()
    helper = str(tmp_path / "Library" / "PrivilegedHelperTools" / "bosun-wake")
    assert wh.safe_target(helper, folder=True) == str(tmp_path / "Library")
    (tmp_path / "Library" / "PrivilegedHelperTools").mkdir()
    assert wh.safe_target(helper, folder=True) == str(tmp_path / "Library" / "PrivilegedHelperTools")
    assert wh.safe_target(helper, folder=False) == helper


def look(**changes: object) -> wh.Look:
    base = {"wake": True, "helper": True, "rule": True, "current": True, "unsafe": (), "allowed": True}
    return wh.Look(**{**base, **changes})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("found", "level", "words"),
    [
        (look(), "ok", "without your password"),
        (look(helper=False, rule=False), "ok", "only with your password"),
        (look(unsafe=("/x can be written by its group or others",)), "fail", "not safe to run as root: /x"),
        (look(rule=False), "warn", "half set up (its sudoers rule is not there)"),
        (look(helper=False), "warn", "half set up (the helper its sudoers rule names is not there)"),
        (look(current=False), "warn", "an older bosun's"),
        (look(allowed=False), "warn", "sudo still asks for your password"),
    ],
)
def test_doctor_says_one_line(found: wh.Look, level: str, words: str) -> None:
    line = wh.doctor_line(found)
    assert line is not None
    assert line[0] == level and words in line[1]


def test_doctor_says_nothing_when_bosun_sets_no_wake_and_there_is_no_helper() -> None:
    assert wh.doctor_line(look(wake=False, helper=False, rule=False)) is None


def test_doctor_names_a_helper_left_behind_even_when_bosun_sets_no_wake() -> None:
    line = wh.doctor_line(look(wake=False, allowed=False))
    assert line is not None and line[0] == "warn"


def test_look_compares_the_helper_with_this_bosun_s(tmp_path: Path) -> None:
    env = {wh.TEST_ROOT: str(tmp_path)}
    where = wh.paths(env)
    for path in (where.helper, where.rule):
        Path(path).parent.mkdir(parents=True)
        Path(path).parent.chmod(0o755)
    Path(where.helper).write_bytes(HELPER.read_bytes())
    Path(where.helper).chmod(0o755)
    Path(where.rule).write_text(wh.rule(os.getuid(), where.helper))
    Path(where.rule).chmod(0o440)
    tmp_path.chmod(0o755)
    found = wh.look(env, wake=True, allowed=True, source=str(HELPER))
    assert found == wh.Look(True, True, True, True, (), True)
    Path(where.helper).chmod(0o775)
    Path(where.helper).write_text("#!/bin/sh\n")
    changed = wh.look(env, wake=True, allowed=True, source=str(HELPER))
    assert not changed.current and changed.unsafe == (
        f"{where.helper} can be written by its group or others",
    )


def test_main_says_the_paths_and_the_rule(capsys: pytest.CaptureFixture[str]) -> None:
    assert wh.main(["paths"]) == 0
    helper, rule = capsys.readouterr().out.splitlines()
    assert helper.endswith(wh.HELPER) and rule.endswith(wh.RULE)
    assert wh.main(["rule", "--uid", "501"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"#501 ALL=(root) NOPASSWD: {helper}"
