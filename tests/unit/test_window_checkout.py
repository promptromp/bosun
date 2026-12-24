"""lib/window_checkout.py: whether a repo window's checkout is behind its default branch, on real scratch git
repositories (an origin, a clone the window starts in, and a second clone that moves the branch on)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import window_checkout


IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *IDENTITY, "-C", str(folder), *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


def commit(folder: Path, name: str) -> None:
    (folder / name).write_text(name)
    git(folder, "add", name)
    git(folder, "commit", "-qm", name)


@pytest.fixture
def clones(tmp_path: Path) -> tuple[Path, Path]:
    """The window's checkout and another clone of the same origin, both on main with one commit."""
    origin, window, other = tmp_path / "origin.git", tmp_path / "window", tmp_path / "other"
    subprocess.run(["git", *IDENTITY, "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(
        ["git", *IDENTITY, "clone", "-q", str(origin), str(other)], check=True, capture_output=True
    )
    commit(other, "first")
    git(other, "push", "-q", "origin", "main")
    subprocess.run(
        ["git", *IDENTITY, "clone", "-q", str(origin), str(window)], check=True, capture_output=True
    )
    return window, other


def moved_on(window: Path, other: Path, commits: int) -> None:
    for number in range(commits):
        commit(other, f"later-{number}")
    git(other, "push", "-q", "origin", "main")
    git(window, "fetch", "-q")


def test_a_current_checkout_is_ok(clones: tuple[Path, Path]) -> None:
    window, _ = clones
    found = window_checkout.facts(window)
    assert found is not None and (found.branch, found.default_ref, found.behind) == ("main", "origin/main", 0)
    line = window_checkout.doctor_line("w", found)
    assert line is not None and line[0] == "ok" and "is current with origin/main" in line[1]


def test_a_checkout_behind_its_default_branch_is_warned(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 3)
    found = window_checkout.facts(window / "")
    assert found is not None and found.behind == 3 and not found.changed
    assert found.fetched is not None
    level, text = window_checkout.doctor_line("w", found) or ("", "")
    assert level == "warn"
    assert "is 3 commit(s) behind origin/main (as of its last fetch, " in text
    assert f"git -C {window} pull --ff-only, then restart the window" in text


def test_changes_in_tracked_files_are_said(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 1)
    (window / "first").write_text("edited")
    (window / "untracked.md").write_text("notes")  # untracked files are no change
    found = window_checkout.facts(window)
    assert found is not None and found.changed
    assert "it has uncommitted changes" in (window_checkout.doctor_line("w", found) or ("", ""))[1]


def test_another_branch_is_the_windows_own_work(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 2)
    git(window, "switch", "-q", "-c", "feature")
    assert window_checkout.doctor_line("w", window_checkout.facts(window)) is None


def test_no_checkout_or_no_remote_says_nothing(tmp_path: Path) -> None:
    assert window_checkout.facts(tmp_path) is None
    local = tmp_path / "local"
    local.mkdir()
    git(local, "init", "-q")
    commit(local, "only")
    assert window_checkout.facts(local) is None
    assert window_checkout.doctor_line("w", None) is None


def test_a_checkout_that_never_fetched_says_so() -> None:
    found = window_checkout.Facts(Path("/r"), "main", "origin/main", 2, False, None)
    assert "(it never fetched)" in (window_checkout.doctor_line("w", found) or ("", ""))[1]
    dated = window_checkout.Facts(
        Path("/r"), "main", "origin/main", 0, False, datetime(2026, 12, 13, tzinfo=UTC)
    )
    assert "(as of its last fetch, 2026-12-13)" in (window_checkout.doctor_line("w", dated) or ("", ""))[1]


def test_the_command_prints_the_line(clones: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    window, other = clones
    moved_on(window, other, 1)
    sessions = ["--sessions-file", str(window.parent / "none.yml")]
    assert window_checkout.main(["doctor", "--window", "w", "--dir", str(window), *sessions]) == 0
    assert capsys.readouterr().out.startswith("warn\tw: ")


ELSEWHERE = Path("/nonexistent/bosun-root")


def launch(
    folder: Path, sessions: Path, capsys: pytest.CaptureFixture[str], window: str = "w", default: str = "1"
) -> str:
    """What `update` prints as `bosun launch` runs it for <window> in <folder>."""
    given = ["--window", window, "--dir", str(folder), "--sessions-file", str(sessions)]
    code = window_checkout.main(["update", *given, "--bosun-root", str(ELSEWHERE), "--default", default])
    assert code == 0, "a launch goes on whatever happens"
    return capsys.readouterr().out.strip()


def doctor(folder: Path, sessions: Path, capsys: pytest.CaptureFixture[str], window: str = "w") -> str:
    given = ["--window", window, "--dir", str(folder), "--sessions-file", str(sessions)]
    assert window_checkout.main(["doctor", *given]) == 0
    return capsys.readouterr().out.strip()


def listed(folder: Path, says: str = "") -> Path:
    """A sessions.yml beside <folder> that lists window w there, with the line <says>, and one elsewhere."""
    path = folder.parent / "sessions.yml"
    entry = f"  - name: w\n    dir: {folder}\n" + (f"    {says}\n" if says else "")
    path.write_text(f"sessions:\n{entry}  - name: api\n    dir: {folder.parent / 'other'}\n")
    return path


@pytest.fixture
def behind(clones: tuple[Path, Path]) -> Path:
    """The window's checkout, one commit behind upstream, which it has fetched."""
    moved_on(*clones, 1)
    return clones[0]


@pytest.mark.parametrize("value", ["false", "no", "off", '"false"', "False", "0"])
def test_a_window_keeps_its_checkout(behind: Path, value: str, capsys: pytest.CaptureFixture[str]) -> None:
    before = git(behind, "rev-parse", "HEAD")
    sessions = listed(behind, f"fast_forward: {value}")
    said = launch(behind, sessions, capsys)
    assert said == f"{behind} is left as it is (fast_forward: false for w in sessions.yml)"
    assert git(behind, "rev-parse", "HEAD") == before


def test_a_kept_checkout_is_not_even_fetched(
    clones: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    window, other = clones
    commit(other, "later")
    git(other, "push", "-q", "origin", "main")
    before = git(window, "rev-parse", "origin/main")
    launch(window, listed(window, "fast_forward: false"), capsys)
    assert git(window, "rev-parse", "origin/main") == before


def test_it_holds_for_any_window_started_in_that_checkout(
    behind: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = git(behind, "rev-parse", "HEAD")
    sessions = listed(behind, "fast_forward: false")
    (behind / "docs").mkdir()
    for folder in (
        behind,
        behind / "docs",
    ):  # `send --new` lists no entry; a folder inside is the same checkout
        assert "fast_forward: false for w" in launch(folder, sessions, capsys, window="w-review")
    assert git(behind, "rev-parse", "HEAD") == before


def test_another_windows_entry_does_not_keep_it(behind: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sessions = listed(behind)
    for says in ("fast_forward: false", "fast_forward: maybe"):  # api's, whose checkout is another
        sessions.write_text(sessions.read_text() + f"    {says}\n")
        assert "is left as it is" not in launch(behind, sessions, capsys)
        sessions.write_text(sessions.read_text().replace(f"    {says}\n", ""))
    assert git(behind, "rev-parse", "HEAD") == git(behind, "rev-parse", "origin/main")


def test_the_entry_wins_over_the_config_key(behind: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = git(behind, "rev-parse", "HEAD")
    assert launch(behind, listed(behind), capsys, default="0") == ""
    assert launch(behind, behind / "none.yml", capsys, default="0") == ""
    assert git(behind, "rev-parse", "HEAD") == before
    assert "fast-forwarded" in launch(behind, listed(behind, "fast_forward: true"), capsys, default="0")


@pytest.mark.parametrize("says", ["fast_forward: maybe", "fast_forward:", "fast_forward: [false]", "dir: ]"])
def test_a_doubt_leaves_it_as_it_is(behind: Path, says: str, capsys: pytest.CaptureFixture[str]) -> None:
    before = git(behind, "rev-parse", "HEAD")
    sessions = listed(behind, says)
    said = launch(behind, sessions, capsys)
    assert said.startswith(f"{behind} is left as it is: ") and "\n" not in said
    assert git(behind, "rev-parse", "HEAD") == before
    assert doctor(behind, sessions, capsys).startswith("warn\tw: a launch leaves its checkout as it is: ")


def test_doctor_offers_no_pull_for_a_kept_checkout(behind: Path, capsys: pytest.CaptureFixture[str]) -> None:
    said = doctor(behind, listed(behind, "fast_forward: false"), capsys)
    assert said.startswith(f"ok\tw: {behind} is 1 commit(s) behind origin/main (as of its last fetch, ")
    assert said.endswith("; bosun leaves it there (fast_forward: false for w in sessions.yml)")
    assert "pull --ff-only" not in said


def test_update_fast_forwards_a_checkout_behind_its_default_branch(clones: tuple[Path, Path]) -> None:
    window, other = clones
    for number in range(2):
        commit(other, f"later-{number}")
    git(other, "push", "-q", "origin", "main")  # the window has not fetched yet
    (window / "notes.md").write_text("untracked, kept")
    said = window_checkout.update(window, ELSEWHERE)
    assert said == f"fast-forwarded {window} to origin/main (2 commit(s))"
    assert git(window, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
    assert (window / "notes.md").read_text() == "untracked, kept"
    assert window_checkout.update(window, ELSEWHERE) == "", "current: nothing to say"


def test_update_leaves_a_checkout_with_changes(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 1)
    (window / "first").write_text("edited")
    before = git(window, "rev-parse", "HEAD")
    assert "but has uncommitted changes: left as it is" in window_checkout.update(window, ELSEWHERE)
    assert git(window, "rev-parse", "HEAD") == before and (window / "first").read_text() == "edited"


def test_update_leaves_another_branch_and_bosuns_own_folder(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 1)
    before = git(window, "rev-parse", "HEAD")
    assert window_checkout.update(window, window) == ""
    assert window_checkout.update(window, window / "lib" / "..") == ""
    git(window, "switch", "-q", "-c", "feature")
    assert window_checkout.update(window, ELSEWHERE) == ""
    assert git(window, "rev-parse", "HEAD") == before


def test_a_fetch_that_fails_leaves_it_as_it_is(clones: tuple[Path, Path]) -> None:
    window, other = clones
    moved_on(window, other, 1)
    git(window, "remote", "set-url", "origin", str(window.parent / "gone.git"))
    before = git(window, "rev-parse", "HEAD")
    said = window_checkout.update(window, ELSEWHERE)
    assert said == f"could not fetch origin/main into {window}; it starts as it is"
    assert git(window, "rev-parse", "HEAD") == before


def test_update_says_nothing_outside_a_checkout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert launch(tmp_path, tmp_path / "none.yml", capsys) == ""


def test_what_git_cannot_read_is_unknown(clones: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    window, other = clones
    moved_on(window, other, 1)
    real = window_checkout.git

    def failing_status(folder: Path, *args: str, **kwargs: object) -> str | None:
        return None if args[:1] == ("status",) else real(folder, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(window_checkout, "git", failing_status)
    before = real(window, "rev-parse", "HEAD")
    assert window_checkout.facts(window) is None
    assert window_checkout.update(window, ELSEWHERE) == ""
    assert real(window, "rev-parse", "HEAD") == before


def test_a_checkouts_own_ssh_command_is_kept(
    clones: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _ = clones
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    assert window_checkout.fetch_env(window)["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes"
    git(window, "config", "core.sshCommand", "ssh -i ~/.ssh/other")
    assert "GIT_SSH_COMMAND" not in window_checkout.fetch_env(window)
    assert window_checkout.fetch_env(window)["GIT_TERMINAL_PROMPT"] == "0"
