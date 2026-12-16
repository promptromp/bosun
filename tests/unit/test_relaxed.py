"""lib/relaxed.py: the families of relaxed commands, read exactly; all names and profiles are fictional."""

from __future__ import annotations

import contextlib
import io
import unittest

import relaxed
from relaxed import Grant


READ = [Grant("aws-read")]
SPOT = [Grant("aws-spot")]
EVERY = [Grant(name) for name in relaxed.FAMILIES]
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

    def test_every_family_is_aws_and_never_git_gh_or_bosun(self) -> None:
        """git, gh and bosun go by bosun's own shapes, never widened by a family."""
        for name, family in relaxed.FAMILIES.items():
            with self.subTest(name=name):
                self.assertEqual(family.program, "aws")
                self.assertTrue(family.summary)
                self.assertTrue(family.verbs)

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
