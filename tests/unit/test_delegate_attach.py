"""lib/delegate_attach.py: a file handed over with a task, copied into the window's worktrees folder."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_changes
import delegate_attach
from delegate_attach import AttachError


IDS = ["task:2026-12-07/ab12cd"]
SLUG = "task-2026-12-07-ab12cd"


def git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, stdin=subprocess.DEVNULL)
    return path


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    home = tmp_path / "home"
    repo = git_repo(home / "Development" / "acme-api")
    state = home / ".local" / "state" / "bosun"
    state.mkdir(parents=True)
    shot = home / "Desktop" / "shot.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNG fake")
    return {"home": home, "repo": repo, "state": state, "shot": shot}


def env_for(world: dict[str, Path]) -> dict[str, str]:
    return {
        "BOSUN_CONFIG_DIR": str(world["home"] / ".config" / "bosun"),
        "BOSUN_LOG_DIR": str(world["state"] / "logs"),
        "BOSUN_INSTALL": str(world["home"] / ".local" / "share" / "bosun"),
    }


def attach(world: dict[str, Path], *paths: Path | str, directory: Path | None = None) -> list[Path]:
    where = str(directory or world["repo"])
    return delegate_attach.attach([str(p) for p in paths], where, IDS, world["state"], env_for(world))


def test_worktrees_folder_is_the_shells_beside_the_repository(world: dict[str, Path]) -> None:
    repo = world["repo"]
    expected = str(repo.with_name("acme-api.worktrees"))
    assert delegate_attach.worktrees_folder(str(repo)) == expected
    (repo / "src").mkdir()
    assert delegate_attach.worktrees_folder(str(repo / "src")) == expected
    assert delegate_attach.worktrees_folder(str(world["home"] / "Desktop")) == ""  # not a repository


def test_a_file_is_copied_into_the_items_folder_there(world: dict[str, Path]) -> None:
    (copy,) = attach(world, world["shot"])
    folder = world["repo"].with_name("acme-api.worktrees")
    assert copy == folder / ".bosun-attachments" / SLUG / "shot.png"
    assert copy.read_bytes() == world["shot"].read_bytes()
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    assert not world["repo"].joinpath(".bosun-attachments").exists()  # never in the repository
    # the window had not made its folder yet: made now, and on record for bosun uninstall
    assert str(folder) in agent_changes.folders_made(world["state"])
    assert delegate_attach.lines([copy]) == f"{delegate_attach.HEADER}\n- {copy}"


def test_a_name_taken_gets_a_number_and_nothing_is_overwritten(world: dict[str, Path]) -> None:
    (first,) = attach(world, world["shot"])
    first.write_bytes(b"the window changed it")
    (second,) = attach(world, world["shot"])
    assert (first.name, second.name) == ("shot.png", "shot-2.png")
    assert first.read_bytes() == b"the window changed it"


def test_a_link_planted_at_the_name_is_never_written_through(world: dict[str, Path]) -> None:
    (first,) = attach(world, world["shot"])
    victim = world["home"] / "victim.txt"
    victim.write_text("mine")
    first.unlink()
    first.symlink_to(victim)
    (copy,) = attach(world, world["shot"])
    assert copy.name == "shot-2.png"
    assert victim.read_text() == "mine"


def test_an_attachments_folder_that_is_a_link_is_refused(world: dict[str, Path]) -> None:
    folder = world["repo"].with_name("acme-api.worktrees")
    folder.mkdir()
    elsewhere = world["home"] / "elsewhere"
    elsewhere.mkdir()
    (folder / ".bosun-attachments").symlink_to(elsewhere)
    with pytest.raises(AttachError, match="not a folder"):
        attach(world, world["shot"])
    assert list(elsewhere.iterdir()) == []


def test_every_file_is_checked_before_any_is_copied(world: dict[str, Path]) -> None:
    with pytest.raises(AttachError, match=r"missing\.png"):
        attach(world, world["shot"], world["home"] / "missing.png")
    assert not world["repo"].with_name("acme-api.worktrees").joinpath(".bosun-attachments").exists()


@pytest.mark.parametrize(
    ("make", "why"),
    [
        (lambda w: w["home"] / "Desktop", "not a file"),
        (lambda w: w["home"] / "nothing-here.png", "No such file"),
        (lambda w: w["state"] / "ledger.json", "bosun's own folders"),
        (lambda w: w["home"] / ".config" / "bosun" / "bosun.env", "bosun's own folders"),
    ],
)
def test_what_is_refused(world: dict[str, Path], make: object, why: str) -> None:
    path: Path = make(world)  # type: ignore[operator]
    if "bosun" in path.parts and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("SECRET=1")
    with pytest.raises(AttachError, match=why):
        attach(world, path)


def test_too_large_is_refused(world: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(delegate_attach, "MAX_BYTES", 4)
    with pytest.raises(AttachError, match="over"):
        attach(world, world["shot"])


def test_a_link_is_followed_to_the_file_it_leads_to(world: dict[str, Path]) -> None:
    link = world["home"] / "latest.png"
    link.symlink_to(world["shot"])
    (copy,) = attach(world, link)
    assert copy.name == "latest.png" and not copy.is_symlink()
    assert copy.read_bytes() == world["shot"].read_bytes()


def test_a_window_outside_a_repository_has_nowhere_to_copy_to(world: dict[str, Path]) -> None:
    with pytest.raises(AttachError, match="not in a git repository"):
        attach(world, world["shot"], directory=world["home"] / "Desktop")


def test_names_are_kept_plain() -> None:
    assert (
        delegate_attach.safe_name("Screen Shot 2026-12-07 at 10.12.png")
        == "Screen Shot 2026-12-07 at 10.12.png"
    )
    assert delegate_attach.safe_name("../../.ssh") == "ssh"
    assert delegate_attach.safe_name("...") == delegate_attach.FALLBACK_NAME
    assert delegate_attach.safe_name("a;rm -rf $HOME`x`.txt") == "a-rm -rf -HOME-x-.txt"
    assert len(delegate_attach.safe_name("x" * 500)) == delegate_attach.MAX_NAME
    assert delegate_attach.item_folder_name(["task:2026-12-07/ab12cd", "slack:C0/1"]) == (
        "task-2026-12-07-ab12cd+slack-C0-1"
    )
    assert list(delegate_attach.candidate_names("a.png"))[:3] == ["a.png", "a-2.png", "a-3.png"]
    assert list(delegate_attach.candidate_names("README"))[:2] == ["README", "README-2"]


def test_the_copy_is_readable_by_its_owner_only(world: dict[str, Path]) -> None:
    (copy,) = attach(world, world["shot"])
    assert stat.S_IMODE(os.stat(copy.parent).st_mode) == 0o700
