"""lib/relaxed.py: the families of relaxed commands, read exactly; all names and profiles are fictional."""

from __future__ import annotations

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import relaxed
from relaxed import Grant


READ = [Grant("aws-read")]
SPOT = [Grant("aws-spot")]
EVERY = [Grant(name) for name in relaxed.FAMILIES]
BRANCH_NAME = re.compile(r"[a-z][a-z0-9-]*")  # a plain branch's name, as bosun's own rule reads it here


def plain_branch(name: str) -> bool:
    return BRANCH_NAME.fullmatch(name) is not None


PRICES = (
    "aws --profile acme-dev --region us-east-1 ec2 describe-spot-price-history --instance-types g6.xlarge "
    "g6.2xlarge --product-descriptions Linux/UNIX --start-time 2026-12-15T00:00:00Z --max-items 5 "
    "--query SpotPriceHistory[*].SpotPrice --output text"
)


def words(command: str) -> list[str]:
    return command.split()


class GrantsTest(unittest.TestCase):
    def test_names_and_profiles(self) -> None:
        grants, problems = relaxed.grants_in(" aws-read, aws-spot@acme-dev ,,")
        self.assertEqual(problems, [])
        self.assertEqual(grants, [Grant("aws-read"), Grant("aws-spot", "acme-dev")])
        self.assertEqual([str(grant) for grant in grants], ["aws-read", "aws-spot@acme-dev"])
        self.assertEqual(relaxed.grants_in(""), ([], []))

    def test_what_is_no_family_or_profile(self) -> None:
        for text, said in [
            ("aws-write", "'aws-write' is no family"),
            ("all", "'all' is no family"),
            ("aws-read@", "an AWS profile's name"),
            ("aws-read@a b", "an AWS profile's name"),
            ("aws-read@x;y", "an AWS profile's name"),
        ]:
            with self.subTest(text=text):
                grants, problems = relaxed.grants_in(text)
                self.assertEqual(grants, [])
                self.assertIn(said, problems[0])

    def test_every_family_is_aws_or_git_and_never_gh_or_bosun(self) -> None:
        """gh and bosun go by bosun's own shapes, never widened by a family; a git family has its own check,
        an aws family its verbs."""
        for name, family in relaxed.FAMILIES.items():
            with self.subTest(name=name):
                self.assertIn(family.program, {"aws", "git"})
                self.assertTrue(family.summary)
                self.assertEqual(family.program == "git", family.git is not None)
                self.assertEqual(family.program == "aws", bool(family.verbs))

    def test_only_an_aws_family_takes_a_profile(self) -> None:
        self.assertEqual(relaxed.grants_in("git-local"), ([Grant("git-local")], []))
        grants, problems = relaxed.grants_in("git-local@acme-dev")
        self.assertEqual(grants, [])
        self.assertIn("only an aws family", problems[0])

    def test_check_prints_the_list_or_refuses(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relaxed.main(["check", "--list=aws-read , aws-spot@acme-dev"]), 0)
        self.assertEqual(out.getvalue(), "aws-read,aws-spot@acme-dev\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(relaxed.main(["check", "--list=aws-read,aws-admin"]), 1)
        self.assertIn("'aws-admin' is no family", err.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relaxed.main(["families"]), 0)
        self.assertIn("aws-spot\t", out.getvalue())


class AllowsTest(unittest.TestCase):
    def test_reads_as_a_window_writes_them(self) -> None:
        for command in [
            PRICES,
            "aws ec2 describe-instances --instance-ids i-0000000000000001 --output json",
            "aws --profile=acme-dev ec2 describe-instances --filters Name=instance-state-name,Values=running",
            "aws ec2 describe-spot-instance-requests --spot-instance-request-ids sir-00000001 sir-00000002",
            "aws ec2 describe-instance-type-offerings --location-type availability-zone --region us-west-2",
            "aws ec2 describe-availability-zones --all-availability-zones",
            "aws ec2 wait instance-running --instance-ids i-0000000000000001",
            "aws s3 ls",
            "aws s3 ls s3://acme-bucket/runs/ --recursive --human-readable --summarize",
            (
                "aws ce get-cost-and-usage --time-period Start=2026-12-01,End=2026-12-15 --granularity DAILY "
                "--metrics UnblendedCost --group-by Type=DIMENSION,Key=SERVICE"
            ),
            "aws service-quotas get-service-quota --service-code ec2 --quota-code L-00000000",
            "aws sts get-caller-identity",
            "aws --no-cli-pager ec2 describe-regions --all-regions",
        ]:
            with self.subTest(command=command):
                self.assertTrue(relaxed.allows(words(command), READ))
                self.assertFalse(relaxed.allows(words(command), []))

    def test_spot_requests(self) -> None:
        for command in [
            "aws ec2 request-spot-instances --instance-count 1 --type one-time --launch-specification {}",
            "aws ec2 cancel-spot-instance-requests --spot-instance-request-ids sir-00000001",
            "aws ec2 cancel-spot-instance-requests --spot-instance-request-ids sir-00000001 --dry-run",
            PRICES,
        ]:
            with self.subTest(command=command):
                self.assertTrue(relaxed.allows(words(command), SPOT))
        self.assertFalse(
            relaxed.allows(words("aws ec2 cancel-spot-instance-requests --spot-instance-request-ids s"), READ)
        )
        self.assertFalse(relaxed.allows(words("aws ec2 describe-instances"), SPOT))

    def test_what_no_family_runs(self) -> None:
        """Writes, deletions, reads that return a secret or write a file, and every other service."""
        for command in [
            "aws ec2 terminate-instances --instance-ids i-0000000000000001",
            "aws ec2 run-instances --image-id ami-00000001",
            "aws ec2 get-password-data --instance-id i-0000000000000001",
            "aws ec2 describe-instance-attribute --instance-id i-1 --attribute userData",
            "aws ec2 describe-launch-template-versions --launch-template-id lt-1",
            "aws s3 cp s3://acme-bucket/a .",
            "aws s3 rm s3://acme-bucket/a",
            "aws s3 sync . s3://acme-bucket/",
            "aws s3 presign s3://acme-bucket/a",
            "aws s3api get-object --bucket acme-bucket --key a out",
            "aws secretsmanager get-secret-value --secret-id x",
            "aws ssm get-parameter --name x --with-decryption",
            "aws ecr get-login-password",
            "aws sts assume-role --role-arn x --role-session-name y",
            "aws iam list-users",
            "aws configure list",
            "aws",
            "aws ec2",
            "git status",
        ]:
            with self.subTest(command=command):
                self.assertFalse(relaxed.allows(words(command), EVERY))

    def test_options_that_reach_elsewhere_or_read_a_file(self) -> None:
        base = "aws ec2 describe-instances"
        for extra in [
            "--endpoint-url https://example.com",
            "--endpoint https://example.com",  # an abbreviation is no name on the list
            "--debug",
            "--no-verify-ssl",
            "--ca-bundle ca.pem",
            "--no-sign-request",
            "--cli-input-json file://in.json",
            "--cli-input-yaml {}",
            "--cli-auto-prompt",
            "--generate-cli-skeleton",
            "--filters file://filters.json",
            "--filters FILE://filters.json",
            "--filters fileb://filters.json",
            "--filters https://example.com/filters.json",
            "--filters Name@=file:///etc/hosts,Values=a",  # the shorthand reads a file for a key with @=
            "--filters Name=tag:a,Values@=fileb://key.pem",
            "--filters Name=x,Values=FILE://y",
            "--output bogus",
            "--profile",
            "--query",
            "--instance-ids",
            "-h",
            "--recursive",  # a flag of another verb
            "--dry-run i-0000000000000001",  # a word after a flag would be a positional
            "i-0000000000000001",  # no positional for a describe
        ]:
            command = f"{base} {extra}"
            with self.subTest(command=command):
                self.assertFalse(relaxed.allows(words(command), EVERY))
        self.assertFalse(relaxed.allows(words("aws --debug ec2 describe-instances"), EVERY))
        self.assertFalse(relaxed.allows(words("aws --query file://q.txt ec2 describe-instances"), EVERY))
        self.assertFalse(relaxed.allows(words("aws --output=bogus ec2 describe-instances"), EVERY))
        self.assertFalse(relaxed.allows(words("aws --region -x ec2 describe-instances"), EVERY))
        self.assertFalse(relaxed.allows(words("aws --endpoint-url=https://x ec2 describe-instances"), EVERY))
        self.assertFalse(
            relaxed.allows(
                words("aws ec2 request-spot-instances --launch-specification file://spec.json"), EVERY
            )
        )

    def test_positionals_of_s3_ls_and_wait(self) -> None:
        for command in [
            "aws s3 ls /etc",
            "aws s3 ls s3://a s3://b",
            "aws ec2 wait",
            "aws ec2 wait password-data-available --instance-id i-1",
            "aws ec2 wait instance-running instance-stopped",
        ]:
            with self.subTest(command=command):
                self.assertFalse(relaxed.allows(words(command), EVERY))

    def test_a_pinned_profile_is_named_by_the_command_once(self) -> None:
        pinned = [Grant("aws-spot", "acme-dev")]
        cancel = "aws ec2 cancel-spot-instance-requests --spot-instance-request-ids sir-00000001"
        self.assertTrue(relaxed.allows(words(f"aws --profile acme-dev {cancel[4:]}"), pinned))
        self.assertTrue(relaxed.allows(words(f"{cancel} --profile acme-dev"), pinned))
        self.assertTrue(relaxed.allows(words(f"{cancel} --profile=acme-dev"), pinned))
        for command in [
            cancel,  # the window's default profile is no part of the command
            f"{cancel} --profile acme-prod",
            f"aws --profile acme-dev {cancel[4:]} --profile acme-prod",
            f"aws --profile acme-dev {cancel[4:]} --profile acme-dev",
        ]:
            with self.subTest(command=command):
                self.assertFalse(relaxed.allows(words(command), pinned))
        self.assertTrue(relaxed.allows(words(cancel), [*pinned, Grant("aws-spot")]))


if __name__ == "__main__":
    unittest.main()


class GitLocalTest(unittest.TestCase):
    """The git-local family over a scratch folder: its own shapes, with bosun's git rules handed in as
    passing everything, so that what is refused here is the family's own refusal."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.work = self.root / "r1"
        self.place = self.root / "brain" / "00000000-0000-0000-0000-000000000001" / "scratch"
        for folder in (self.work, self.place):
            folder.mkdir(parents=True)
        self.where = relaxed.Where(
            str(self.work), (str(self.work), str(self.place)), lambda _: True, plain_branch
        )

    def allowed(self, command: str, grants: list[Grant] | None = None) -> bool:
        return relaxed.allows(command.split(), [Grant("git-local")] if grants is None else grants, self.where)

    def assert_allowed(self, *commands: str) -> None:
        for command in commands:
            self.assertTrue(self.allowed(command), command)

    def assert_refused(self, *commands: str) -> None:
        for command in commands:
            self.assertFalse(self.allowed(command), command)

    def test_reads_fetches_and_fast_forwards(self) -> None:
        self.assert_allowed(
            "git status",
            "git log -5",
            "git diff",
            "git show HEAD",
            "git fetch origin",
            "git pull --ff-only",
            "git pull --ff-only origin main",
            "git pull -q --ff-only",
        )
        self.assert_refused(
            "git pull", "git pull origin main", "git pull --rebase", "git pull --ff-only --no-ff"
        )

    def test_never_a_push_merge_reset_rebase_or_clean(self) -> None:
        self.assert_refused(
            "git push origin feature",
            "git push -f origin feature",
            "git merge main",
            "git reset --hard",
            "git rebase main",
            "git clean -fd",
            "git cherry-pick abc",
            "git commit -m x",
            "git branch -D x",
            "git",
            "gh pr merge 5",
            "bosun ledger list",
        )

    def test_checkout_and_switch_only_move_between_branches(self) -> None:
        self.assert_allowed(
            "git checkout main",
            "git checkout -b fix",
            "git checkout -b fix main",
            "git checkout -q main",
            "git switch main",
            "git switch -c fix",
            "git switch -c fix HEAD",
            "git switch --detach main",
        )
        self.assert_refused(
            "git checkout -f main",
            "git checkout --force main",
            "git checkout -B fix",
            "git checkout -- a.py",
            "git checkout main -- a.py",
            "git checkout .",
            "git checkout -m main",
            "git checkout -p",
            "git checkout --ours a.py",
            "git checkout -b x -b y",
            "git checkout",
            "git checkout a b",
            "git switch -C fix",
            "git switch -f main",
            "git switch --discard-changes main",
            "git switch --orphan x",
            "git checkout --orphan x",
            "git switch -c x a b",
        )

    def test_no_checkout_in_a_chain(self) -> None:
        """An earlier command of the line could make a name a path; switch takes only branches."""
        chained = relaxed.Where(self.where.cwd, self.where.places, lambda _: True, plain_branch, chained=True)
        grants = [Grant("git-local")]
        self.assertFalse(relaxed.allows(["git", "checkout", "main"], grants, chained))
        self.assertTrue(relaxed.allows(["git", "switch", "main"], grants, chained))

    def test_a_checkout_of_a_name_that_is_also_a_path_is_refused(self) -> None:
        (self.work / "docs").mkdir()
        self.assert_refused("git checkout docs")
        self.assert_allowed("git switch docs")  # switch takes only branches

    def test_stash_saves_and_puts_back_but_never_drops(self) -> None:
        self.assert_allowed(
            "git stash",
            "git stash -u",
            "git stash push",
            "git stash push -m wip",
            "git stash push --message=wip",
            "git stash list",
            "git stash show",
            "git stash show -p stash@{1}",
            "git stash pop",
            "git stash apply 1",
            "git stash pop --index",
        )
        self.assert_refused(
            "git stash drop",
            "git stash clear",
            "git stash branch x",
            "git stash store abc",
            "git stash create",
            "git stash push -- a.py",
            "git stash push -m",
            "git stash -p",
            "git stash -a",
            "git stash pop main",
            "git stash list --all",
            "git stash pop 1 2",
        )

    def test_a_bundle_in_the_windows_folder_or_its_scratch_folder(self) -> None:
        self.assert_allowed(
            "git bundle create acme.bundle HEAD main",
            f"git bundle create {self.place}/acme-main.bundle HEAD main",
            f"git bundle create -q {self.place}/all.bundle --all",
            f"git bundle verify {self.place}/acme-main.bundle",
            f"git bundle verify -q {self.work}/acme.bundle",
            "git bundle list-heads acme.bundle",
            "git bundle list-heads acme.bundle main",
        )

    def test_a_bundle_anywhere_else_or_shaped_otherwise_is_refused(self) -> None:
        self.assert_refused(
            f"git bundle create {self.root}/acme.bundle HEAD",  # beside the window's folder
            f"git bundle create {self.root}/brain/acme.bundle HEAD",
            "git bundle create ../acme.bundle HEAD",
            "git bundle create .git/acme.bundle HEAD",  # a hidden folder of the place
            "git bundle create .acme.bundle HEAD",
            "git bundle create acme.tar HEAD",
            "git bundle create - HEAD",
            "git bundle create acme.bundle",  # no ref
            "git bundle create acme.bundle main..feature",
            "git bundle create acme.bundle refs/heads/main^",
            "git bundle create --output=x acme.bundle HEAD",
            "git bundle verify acme.bundle HEAD",
            "git bundle unbundle acme.bundle",
            "git bundle",
        )

    def test_a_bundle_through_a_symlink_is_refused(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (self.work / "out").symlink_to(outside)
        (self.work / "linked.bundle").symlink_to(outside / "x.bundle")
        self.assert_refused("git bundle create out/x.bundle HEAD", "git bundle create linked.bundle HEAD")

    def test_bosuns_own_rules_bound_every_verb_but_bundle(self) -> None:
        refusing = relaxed.Where(self.where.cwd, self.where.places, lambda _: False, plain_branch)
        for command in ("git status", "git fetch origin", "git checkout main", "git stash"):
            self.assertFalse(relaxed.allows(command.split(), [Grant("git-local")], refusing), command)
        self.assertTrue(
            relaxed.allows(["git", "bundle", "create", "a.bundle", "HEAD"], [Grant("git-local")], refusing)
        )

    def test_only_with_the_family_and_a_place(self) -> None:
        self.assertFalse(self.allowed("git status", READ))
        self.assertFalse(relaxed.allows(["git", "status"], [Grant("git-local")]))  # told no `Where`
