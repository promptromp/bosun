"""Unit tests for pre-approvals (lib/approvals.py's grants, `ledger pre-approve`, the guard letting a
proposal's call through under one): recorded only from my words in the session that named the PRs; the
call still the exact proposal, once, on a ready PR, within the grant's scope, time and runs; a re-queue
only after the last run failed or left the merge queue; and the lists saying who a covered proposal waits
on."""

from __future__ import annotations

import json
import shlex
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import activity
import agent_state
import approvals
import claude_state
import events
import ledger
import phone_answer
import phone_live
import phone_proposals
import phone_report
import queue_watch
from test_approvals import OTHER_PR, PR, PR_URL, StandingTestCase, reply, run, typed
from test_post_tool_use import BASH_OK, SESSION


MERGE = f"gh pr merge {PR_URL} --squash"
OTHER_URL = "https://github.com/acme/exporter/pull/103"
SHOWN = f"Both are open: {PR} (VAT breakdown) and {OTHER_PR} (CSV export). Re-queue them once green?"
YES = "approve now, re-queue both as they come"


class PreApprovalTestCase(StandingTestCase):
    """My PR and another, a plan that named both, and my yes to it in the orchestrator's session."""

    def setUp(self) -> None:
        super().setUp()
        run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "CSV export", "--url", OTHER_URL)
        self.session = agent_state.CallingSession("claude", 4242, self.transcript, True)
        self.approving_in(self.session)

    def answered(self, shown: str = SHOWN, said: str = YES) -> None:
        start = datetime.now(UTC) - timedelta(minutes=2)
        self.say(typed("what is left?", start), reply(shown, start + timedelta(seconds=10)))
        self.say(typed(said, start + timedelta(seconds=20)))

    def grant(self, *extra: str, ids: tuple[str, ...] = (PR, OTHER_PR)) -> str:
        self.answered()
        return str(run("pre-approve", *ids, "--quote", YES, *extra))

    def merge_call(self, command: str = MERGE) -> dict[str, Any]:
        return {**self.event("Bash", command=command), "session_id": SESSION}

    def ready(self, item_id: str = PR) -> None:
        self.hand_over(item_id)
        self.report(item_id=item_id)

    def fixed(self, item_id: str = PR) -> None:
        """Its window took the fix and reported green again, a minute after the merge run (the ledger's
        times are whole seconds)."""
        later = (datetime.now(UTC) + timedelta(minutes=1)).isoformat(timespec="seconds")
        with mock.patch.object(ledger, "now", return_value=later):
            self.ready(item_id)

    def settle(self, call: dict[str, Any]) -> None:
        event = {
            **call,
            "hook_event_name": approvals.POST_TOOL_USE,
            "tool_use_id": "t1",
            "tool_response": BASH_OK,
        }
        self.assertIsNone(self.respond("--post-tool-use", event))

    def drop(self, item_id: str = PR) -> None:
        """What bosun queue-watch records when the PR left the merge queue."""
        with ledger.locked_ledger(write=True) as book:
            ledger.record(
                book["items"][item_id], approvals.QUEUE_DROPPED, "conflicts with main", cause="conflict"
            )

    def items(self) -> dict[str, Any]:
        items: dict[str, Any] = json.loads(ledger.STORE.ledger_file.read_text())["items"]
        return items


class RecordTest(PreApprovalTestCase):
    def test_recorded_on_each_named_pr_from_my_answer_to_what_named_them(self) -> None:
        out = self.grant("--until", "8h", "--runs", "2")
        self.assertIn(f"pre-approved merge on {PR}, {OTHER_PR}", out)
        for item_id in (PR, OTHER_PR):
            entry = self.item(item_id)["history"][-1]
            self.assertEqual(entry["event"], approvals.PRE_APPROVED)
            self.assertEqual((entry["note"], entry["action"], entry["runs"]), (YES, "merge", 2))
            self.assertEqual(entry["transcript"], str(self.transcript))
            self.assertEqual(entry[approvals.VERIFIED_KEY], entry["at"])
        listing = run("pre-approvals")
        self.assertIn(f"{PR}  merge until", listing)
        self.assertIn("0 of 2 merge run(s) used", listing)

    def test_refused_from_a_terminal_and_for_words_that_did_not_answer_the_prs(self) -> None:
        self.approving_in(None)
        self.answered()
        with self.assertRaisesRegex(ledger.LedgerError, "orchestrator's session"):
            run("pre-approve", PR, "--quote", YES)
        self.approving_in(self.session)
        for shown, said, quote in [
            (SHOWN.replace(OTHER_PR, "the other one"), YES, YES),  # did not name every PR
            (SHOWN, YES, "re-queue all of them"),  # not my words
        ]:
            with self.subTest(shown=shown, quote=quote):
                self.transcript.write_text("")
                self.answered(shown, said)
                with self.assertRaisesRegex(ledger.LedgerError, "does not count as my pre-approval"):
                    run("pre-approve", PR, OTHER_PR, "--quote", quote)
        self.assertEqual(run("pre-approvals"), "no pre-approval holds now")

    def test_recorded_at_once_when_my_words_name_each_pr_by_its_number(self) -> None:
        said = "pre approve 102 and #103"
        self.answered(SHOWN.replace(PR, "the VAT one").replace(OTHER_PR, "the CSV one"), said)
        out = run("pre-approve", PR, OTHER_PR, "--quote", said)
        self.assertIn(f"pre-approved merge on {PR}, {OTHER_PR}", out)
        for item_id in (PR, OTHER_PR):
            self.assertEqual(self.item(item_id)["history"][-1]["note"], said)

    def test_refused_when_my_words_leave_a_pr_unnamed(self) -> None:
        for said in ("pre approve 102", "pre approve 1020 and 103", "pre approve v102 and 103"):
            with self.subTest(said=said):
                self.transcript.write_text("")
                self.answered("Two PRs are open. Re-queue them once green?", said)
                with self.assertRaisesRegex(ledger.LedgerError, "its number will do"):
                    run("pre-approve", PR, OTHER_PR, "--quote", said)
        self.assertEqual(run("pre-approvals"), "no pre-approval holds now")

    def test_names_pr_by_id_url_or_number_alone(self) -> None:
        for words in (PR, PR_URL, "102", "#102", "PR 102, please", "(102)", "102.", "102 and 103"):
            with self.subTest(words=words):
                self.assertTrue(approvals.names_pr(words, PR))
        counts = ("102 runs", "102 times", "for 102h", "102 hours", "102 days", "102 min", "102:00", "1:102")
        for words in ("1020", "v102", "2102", "102-b", "pull/1020", "acme/other#102x", *counts):
            with self.subTest(words=words):
                self.assertFalse(approvals.names_pr(words, PR))

    def test_verified_when_recording_takes_into_the_next_second(self) -> None:
        later = (datetime.now(UTC) + timedelta(seconds=1)).isoformat(timespec="seconds")
        self.answered()
        with mock.patch.object(ledger, "now", return_value=later):
            run("pre-approve", PR, "--quote", YES)
        entry = self.item(PR)["history"][-1]
        self.assertEqual(entry[approvals.VERIFIED_KEY], entry["at"])
        self.assertTrue(approvals.Grant.of(entry).verified)

    def test_its_scope_is_bounded(self) -> None:
        run("upsert", "task:2026-12-05/abc123", "--kind", "task", "--title", "a task")
        for args, error in [
            (("task:2026-12-05/abc123",), "only my own PRs"),
            ((PR, "--until", "8d"), "at most 7 days"),
            ((PR, "--until", "2020-01-01T00:00:00+00:00"), "in the future"),
            ((PR, "--runs", "0"), "1 to 10 runs"),
            ((PR, "--runs", "11"), "1 to 10 runs"),
        ]:
            with self.subTest(args=args):
                self.answered()
                with self.assertRaisesRegex(ledger.LedgerError, error):
                    run("pre-approve", *args, "--quote", YES)

    def test_revoke_ends_it(self) -> None:
        self.grant()
        self.assertIn(f"revoked on {PR}", run("pre-approve", PR, "--revoke", "--note", "hold it"))
        self.assertNotIn(PR + " ", run("pre-approvals"))
        self.assertIn(OTHER_PR, run("pre-approvals"))
        self.assertEqual(run("pre-approve", PR, "--revoke"), "no pre-approval holds on those items")


class GuardTest(PreApprovalTestCase):
    def test_lets_the_proposed_merge_through_once_the_pr_is_ready(self) -> None:
        self.grant()
        run("propose", PR, "--run", MERGE)
        self.assertIn("the PR is not ready", self.denial(self.merge_call()) or "")
        self.ready()
        self.assertIsNone(self.denial(self.merge_call()))
        self.assertTrue(self.allowed(self.merge_call()))
        entry = self.item(PR)["history"][-1]
        self.assertEqual((entry["event"], entry["note"]), (approvals.AUTO_APPROVED, approvals.PRE_APPROVAL))
        self.assertIn(
            f"auto-approved ({approvals.PRE_APPROVAL}) Bash: run: {MERGE}", run("approvals", "--auto")
        )

    def test_my_words_count_from_the_session_that_recorded_it_after_a_restart(self) -> None:
        self.grant()
        self.ready()
        run("propose", PR, "--run", MERGE)
        fresh = Path(self.tmp.name) / "next-morning.jsonl"
        fresh.write_text("")
        self.assertTrue(self.allowed({**self.merge_call(), "transcript_path": str(fresh)}))

    def test_never_without_my_words_in_the_recorded_transcript(self) -> None:
        self.grant()
        self.ready()
        run("propose", PR, "--run", MERGE)
        self.transcript.write_text("")
        self.assertIn("does not count", self.denial(self.merge_call()) or "")
        self.transcript.unlink()
        self.assertFalse(self.allowed(self.merge_call()))

    def test_never_a_call_it_does_not_cover(self) -> None:
        self.grant()
        self.ready()
        for command in [
            f"gh pr merge {PR_URL} --admin",  # past the branch's rules
            f"gh pr merge {OTHER_URL} --squash",  # another PR's URL (an older proposal)
            f"gh pr comment {PR_URL} --body 'merging'",  # another action
        ]:
            with self.subTest(command=command):
                with mock.patch.object(ledger, "check_on_own_pr"):
                    run("propose", PR, "--run", command)
                self.assertFalse(self.allowed(self.merge_call(command)))
        self.assertFalse(self.allowed(self.merge_call()))  # proposed nothing: the exact proposal is the gate

    def test_a_requeue_waits_for_a_drop_and_a_new_green_report(self) -> None:
        self.grant()
        self.ready()
        run("propose", PR, "--run", MERGE)
        call = self.merge_call()
        self.assertTrue(self.allowed(call))
        self.settle(call)
        self.assertIsNone(self.item(PR)["proposal"])
        run("propose", PR, "--run", MERGE)
        self.assertIn("may still be queued", self.denial(self.merge_call()) or "")
        self.drop()
        self.assertIn("not reported CI green since its last merge run", self.denial(self.merge_call()) or "")
        self.fixed()
        self.assertTrue(self.allowed(self.merge_call()))
        self.assertIn("2 of 3 merge run(s) used", run("pre-approvals"))

    def test_its_runs_time_and_revocation_end_it(self) -> None:
        self.grant("--runs", "1")
        self.ready()
        run("propose", PR, "--run", MERGE)
        call = self.merge_call()
        self.assertTrue(self.allowed(call))
        self.settle(call)
        self.drop()
        self.fixed()
        run("propose", PR, "--run", MERGE)
        self.assertIn("used all 1 merge runs", self.denial(self.merge_call()) or "")
        self.ready(OTHER_PR)
        other = f"gh pr merge {OTHER_URL} --squash"
        run("propose", OTHER_PR, "--run", other)
        later = datetime.now(UTC) + timedelta(hours=25)
        with mock.patch.object(approvals, "clock", return_value=later):
            self.assertFalse(self.allowed(self.merge_call(other)))
        run("pre-approve", OTHER_PR, "--revoke")
        self.assertFalse(self.allowed(self.merge_call(other)))


class ListsTest(PreApprovalTestCase):
    def test_a_covered_proposal_waits_on_bosun_not_on_me(self) -> None:
        run("propose", PR, "--run", MERGE)
        self.assertTrue(approvals.needs_you_now(self.items()[PR]))
        self.grant()
        item = self.items()[PR]
        self.assertFalse(approvals.needs_you_now(item))
        self.assertIn("pre-approved until", approvals.label_now(item))
        self.assertEqual(ledger.pending_approval_rows(self.items()), [])
        self.assertIn("pre-approved until", ledger.pending_marker(item, {}))

    def test_one_it_does_not_cover_still_needs_me(self) -> None:
        self.grant("--runs", "1")
        run("propose", PR, "--run", f"gh pr merge {PR_URL} --admin")
        self.assertTrue(approvals.needs_you_now(self.items()[PR]))


class QueueWatchStepTest(PreApprovalTestCase):
    def watched(self) -> queue_watch.Watched:
        run("propose", PR, "--run", MERGE)
        with ledger.locked_ledger(write=True) as book:
            item = book["items"][PR]
            item["proposal"] = None
            ledger.record(item, queue_watch.MERGE_RUN, "carried out", action=f"run: {MERGE}")
        found = queue_watch.watched(self.items()[PR], [])
        assert found is not None
        return found

    def test_the_next_step_needs_no_new_yes_while_a_pre_approval_holds(self) -> None:
        self.grant()
        w = self.watched()
        self.assertTrue(w.pre_approved)
        conflict = queue_watch.Drop(w, queue_watch.CONFLICT, "", "main", auto_merge=False)
        step = queue_watch.next_step(conflict)
        self.assertIn("a pre-approval covers the re-queue until", step)
        self.assertIn(f"bosun ledger propose '{PR}' --run '{MERGE}'", step)
        self.assertNotIn("for my approval", step)
        failed = queue_watch.Drop(
            w, queue_watch.FAILED_RUN, "https://example.com/run/1", "main", auto_merge=False
        )
        self.assertIn(
            "re-check a flaky one and report; once it reports CI green", queue_watch.next_step(failed)
        )

    def test_a_re_proposal_after_an_infrastructure_drop_on_the_green_head_goes_now(self) -> None:
        """Pre-approved and proposed again: on the head its window reported green, the call goes now and the
        window gets no update (a hand-over would make the guard wait for another report)."""
        self.grant()
        w = replace(self.watched(), reproposed=True, green_at="2026-01-05T09:30:00+00:00")
        infra = queue_watch.Drop(w, queue_watch.INFRA, "https://example.com/run/1", "main", auto_merge=False)
        self.assertIn("once its window reports CI green on the new head", queue_watch.next_step(infra))
        step = queue_watch.next_step(replace(infra, green_head="c0ffee" * 7))
        self.assertIn(f"make the call now ({queue_watch.STILL_GREEN})", step)
        self.assertNotIn("delegate --update", step)

    def test_before_the_re_proposal_the_step_on_the_green_head_proposes_and_calls(self) -> None:
        self.grant()
        w = replace(self.watched(), green_at="2026-01-05T09:30:00+00:00")
        infra = queue_watch.Drop(
            w,
            queue_watch.INFRA,
            "https://example.com/run/1",
            "main",
            auto_merge=False,
            green_head="c0ffee" * 7,
        )
        step = queue_watch.next_step(infra)
        self.assertTrue(
            step.startswith(f"nothing to fix, and {queue_watch.STILL_GREEN}: bosun ledger propose")
        )
        self.assertIn("make the call: a pre-approval covers the re-queue until", step)
        self.assertNotIn("delegate --update", step)

    def test_without_one_it_asks_for_my_approval(self) -> None:
        w = self.watched()
        self.assertEqual(w.pre_approved, "")
        step = queue_watch.next_step(queue_watch.Drop(w, queue_watch.CONFLICT, "", "main", auto_merge=False))
        self.assertIn("for my approval", step)


READY = f"gh pr ready {PR_URL}"


class ReadyTest(PreApprovalTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env.pop("BOSUN_STANDING_CLASSES")  # pr-housekeeping would let gh pr ready through by itself

    def test_ready_ahead_of_time_counts_its_runs_apart_from_the_merge(self) -> None:
        self.grant("--action", "ready,merge", "--runs", "1")
        self.assertIn(f"{PR}  merge,ready until", run("pre-approvals"))
        self.ready()
        run("propose", PR, "--run", READY)
        call = self.merge_call(READY)
        self.assertTrue(self.allowed(call))
        self.settle(call)
        run("propose", PR, "--run", MERGE)  # the ready run used no merge run
        self.assertTrue(self.allowed(self.merge_call()))
        self.assertIn("1 of 1 merge run(s) used, 1 of 1 ready run(s) used", run("pre-approvals"))

    def test_only_what_was_named(self) -> None:
        self.grant("--action", "ready")
        self.ready()
        run("propose", PR, "--run", MERGE)
        self.assertFalse(self.allowed(self.merge_call()))  # a merge was not named
        run("propose", PR, "--run", f"gh pr ready {PR_URL} --undo")
        self.assertFalse(self.allowed(self.merge_call(f"gh pr ready {PR_URL} --undo")))
        run("propose", PR, "--run", READY)
        self.assertTrue(self.allowed(self.merge_call(READY)))
        with self.assertRaises(SystemExit):
            run("pre-approve", PR, "--quote", YES, "--action", "comment")


class PhoneOfferTest(PreApprovalTestCase):
    """A pre-approval offered for my yes on the phone: bosun writes its card; Approve records the grant."""

    def state_dir(self) -> Path:
        return ledger.STORE.ledger_file.parent

    def offered(self, until: str = "8h") -> str:
        out = str(run("pre-approve", PR, OTHER_PR, "--offer", "--action", "merge,ready", "--until", until))
        self.assertIn("for my yes on the phone", out)
        offers = [f for f in phone_proposals.proposal_facts(list(self.items().values())) if f.effect]
        found = [f for f in offers if f.label.startswith("Pre-approve")]
        self.assertEqual(len(found), 1)
        return phone_report.proposal_ask_id(found[0])

    def answer(self, ask_id: str, choice: str, record: str = "record-1") -> phone_answer.Outcome:
        outcome = phone_proposals.answer(self.state_dir(), ask_id, choice, None, record, {})
        ledger.configure(self.state_dir())
        return outcome

    def test_its_card_lists_every_pr_and_when_it_ends(self) -> None:
        self.offered()
        facts = next(
            f
            for f in phone_proposals.proposal_facts(list(self.items().values()))
            if f.label.startswith("Pre")
        )
        self.assertTrue(facts.answerable)
        self.assertEqual(facts.label, "Pre-approve: merge and mark ready")
        self.assertIn("acme/exporter#102", facts.body)
        self.assertIn("acme/exporter#103", facts.body)
        self.assertIn("until 20", facts.subtitle)
        self.assertIn("offered on the phone: merge,ready", run("pre-approvals"))
        self.assertNotIn(f"{PR}  merge", run("pre-approvals"))  # nothing granted yet

    def test_approve_records_the_grant_and_the_guard_takes_it_without_words(self) -> None:
        ask = self.offered()
        self.assertEqual(self.answer(ask, "Approve").exit, phone_answer.OK)
        for item_id in (PR, OTHER_PR):
            entry = self.item(item_id)["history"][-1]
            self.assertEqual(
                (entry["event"], entry["via"], entry["answer"]), (approvals.PRE_APPROVED, "phone", "record-1")
            )
        self.assertIn("on the phone", run("pre-approvals"))
        self.assertEqual(
            self.answer(ask, "Approve").exit, phone_answer.OK
        )  # the relay's retry: recorded once
        self.assertEqual(sum(e["event"] == approvals.PRE_APPROVED for e in self.item(PR)["history"]), 1)
        self.ready()
        run("propose", PR, "--run", MERGE)
        self.transcript.write_text("")  # no words of mine anywhere: the phone's Face ID stands for them
        self.assertTrue(self.allowed(self.merge_call()))

    def test_reject_declines_it_and_a_changed_offer_is_another_ask(self) -> None:
        ask = self.offered()
        newer = self.offered("9h")
        self.assertNotEqual(ask, newer)
        self.assertEqual(self.answer(ask, "Approve").exit, phone_answer.GONE)
        self.assertEqual(self.answer(newer, "Reject").exit, phone_answer.OK)
        self.assertEqual(self.item(PR)["history"][-1]["event"], approvals.PRE_APPROVAL_DECLINED)
        self.assertEqual(run("pre-approvals"), "no pre-approval holds now")

    def test_the_report_sends_every_pr_and_the_relay_answer_records_it(self) -> None:
        names = [
            f"mypr:acme/invoice-exporter-service-{n}#{100 + n}" for n in range(approvals.MAX_OFFER_ITEMS)
        ]
        for item_id in names:
            run("upsert", item_id, "--kind", "my-pr", "--title", "t", "--url", approvals.pr_url(item_id))
        ticks = iter(range(100))
        start = datetime.now(UTC).replace(microsecond=0)

        def tick() -> str:  # every write a second later: the PRs' entries never share a time
            return (start + timedelta(seconds=next(ticks))).isoformat(timespec="seconds")

        with mock.patch.object(ledger, "now", side_effect=tick):
            run("pre-approve", *names, "--offer")
        base: dict[str, Any] = {
            "deployment": None,
            "mac_name": None,
            "bosun_version": "v1",
            "running": True,
            "since": None,
            "schedule": None,
            "wake_locked": None,
            "update_available": None,
            "idle_seconds": None,
            "now": datetime.now(UTC),
            "windows": (),
            "watch": (),
            "window": "orchestrator",
        }
        facts = phone_proposals.proposal_facts(list(self.items().values()))
        asks = phone_report.report(phone_report.PhoneFacts(**base, proposals=facts))["asks"]
        offer = next(a for a in asks if a["subtitle"].startswith("GitHub PRs"))
        self.assertTrue(offer["answerable"])
        self.assertEqual(offer["category"], phone_report.DECIDE_AUTH_CATEGORY)
        self.assertTrue(offer["title"].startswith("Pre-approve: merge: acme/invoice-exporter-service-0#100"))
        for item_id in names:
            self.assertIn(item_id.removeprefix("mypr:"), offer["body"])
        args = phone_live.build_parser().parse_args(
            ["answer", offer["id"], "--choice", "Approve", "--answer", "r9"]
        )
        with mock.patch("sys.stdout"):
            code = phone_live.answer_command({"BOSUN_STATE_DIR": str(self.state_dir())}, args)
        ledger.configure(self.state_dir())
        self.assertEqual(code, phone_answer.OK)
        self.assertEqual(self.item(names[-1])["history"][-1]["via"], "phone")

    def test_an_offer_is_bounded_and_records_no_words(self) -> None:
        with self.assertRaisesRegex(ledger.LedgerError, "records no words"):
            run("pre-approve", PR, "--offer", "--quote", YES)
        many = [f"mypr:acme/exporter#{n}" for n in range(200, 200 + approvals.MAX_OFFER_ITEMS + 1)]
        with self.assertRaisesRegex(ledger.LedgerError, "at most"):
            run("pre-approve", *many, "--offer")

    def test_a_grant_with_no_words_and_no_phone_is_refused(self) -> None:
        with ledger.locked_ledger(write=True) as book:
            moment = datetime.now(UTC).replace(microsecond=0)
            grant = approvals.Grant(
                moment.isoformat(), "x", "merge", (moment + timedelta(hours=8)).isoformat(), 3, "", "", False
            )
            ledger.record(book["items"][PR], approvals.PRE_APPROVED, "x", **approvals.grant_entry(grant))
        self.ready()
        run("propose", PR, "--run", MERGE)
        self.assertIn("does not count", self.denial(self.merge_call()) or "")


OFFERED = timedelta(hours=2)  # how long ago the first PR was offered
SAID = "Re 62, 63, 69 and 76 - approved all"


class ChatYesToOfferTest(PreApprovalTestCase):
    """My yes in chat to pre-approvals offered on the phone: the offers name the PRs and the terms, so my
    words typed after them count, as for `ledger approve`."""

    def setUp(self) -> None:
        super().setUp()
        self.start = datetime.now(UTC).replace(microsecond=0) - OFFERED

    def offer(self, *ids: str, after: timedelta = timedelta(0), extra: tuple[str, ...] = ()) -> str:
        """Offer <ids> as of <after> the start; its end time."""
        at = self.start + after
        with (
            mock.patch.object(ledger, "datetime", wraps=datetime) as clock,
            mock.patch.object(ledger, "now", return_value=at.isoformat(timespec="seconds")),
        ):
            clock.now.return_value = at
            run("pre-approve", *ids, "--offer", *extra)
        offer = approvals.latest_offer(self.item(ids[0]))
        assert offer is not None
        return offer.until

    def two_offers(self) -> tuple[str, str]:
        """An offer on each PR, 45 minutes apart, other replies in between: no reply names either PR."""
        first = self.offer(PR)
        self.said("how is the export going?", timedelta(minutes=20), "It is still running.")
        second = self.offer(OTHER_PR, after=timedelta(minutes=45))
        return first, second

    def said(self, text: str, after: timedelta, then: str = "Here is what waits, 62 to 76.") -> None:
        at = self.start + after
        self.say(typed(text, at), reply(then, at + timedelta(seconds=10)))

    def grants(self) -> dict[str, approvals.Grant | None]:
        moment = datetime.now(UTC)
        return {i: approvals.live_grant(self.item(i), moment) for i in (PR, OTHER_PR)}

    def refusal(self, *args: str) -> str:
        with self.assertRaises(ledger.LedgerError) as caught:
            run("pre-approve", *args)
        self.assertEqual(self.grants(), {PR: None, OTHER_PR: None})
        return str(caught.exception)

    def test_one_yes_after_two_offers_grants_both_on_each_offers_terms(self) -> None:
        first, second = self.two_offers()
        self.assertNotEqual(first, second)
        self.said(SAID, timedelta(minutes=100))
        self.said("and what is the weather?", timedelta(minutes=110))  # not my last prompt either
        out = run("pre-approve", PR, OTHER_PR, "--quote", SAID)
        self.assertIn(f"merge on {PR} until {first}", out)
        self.assertIn(f"merge on {OTHER_PR} until {second}", out)
        grants = self.grants()
        self.assertEqual({i: g.until if g else "" for i, g in grants.items()}, {PR: first, OTHER_PR: second})
        self.assertNotIn("offered on the phone", run("pre-approvals"))
        self.ready()
        run("propose", PR, "--run", MERGE)
        self.assertTrue(self.allowed(self.merge_call()))  # the guard takes the same words at the call

    def test_a_pr_my_reply_excludes_is_not_granted(self) -> None:
        self.two_offers()
        said = "Re 62, 63 and 69 - approved, but hold 76 for now"
        self.said(said, timedelta(minutes=100))
        run("pre-approve", PR, "--quote", "Re 62, 63 and 69 - approved")
        grants = self.grants()
        self.assertIsNotNone(grants[PR])
        self.assertIsNone(grants[OTHER_PR])
        run("propose", OTHER_PR, "--run", MERGE.replace(PR_URL, OTHER_URL))
        self.ready(OTHER_PR)
        self.assertFalse(self.allowed(self.merge_call(MERGE.replace(PR_URL, OTHER_URL))))
        self.assertIn(f"offered on the phone: merge on {OTHER_PR}", run("pre-approvals"))
        self.assertIn(OTHER_PR, run("pre-approve", OTHER_PR, "--revoke"))  # which takes the offer back
        self.assertEqual(self.grants()[OTHER_PR], None)
        self.assertNotIn("offered on the phone", run("pre-approvals"))

    def test_leaving_a_pr_out_of_one_shared_offer_ends_the_offer_for_it(self) -> None:
        self.offer(PR, OTHER_PR)
        self.said("yes to the first one only", timedelta(minutes=5))
        run("pre-approve", PR, "--quote", "yes to the first one only")
        with self.assertRaisesRegex(ledger.LedgerError, "does not count"):
            run("pre-approve", OTHER_PR, "--quote", "yes to the first one only")
        self.assertIsNone(self.grants()[OTHER_PR])

    def test_the_calls_terms_must_be_the_offers(self) -> None:
        until = self.offer(PR, OTHER_PR, extra=("--action", "merge,ready", "--runs", "2"))
        self.said(SAID, timedelta(minutes=5))
        for other in (("--until", "20h"), ("--runs", "3"), ("--action", "merge")):
            with self.subTest(other=other):
                why = self.refusal(PR, OTHER_PR, "--quote", SAID, *other)
                self.assertIn("without --action, --until and --runs", why)
                self.assertIn("Only if they did not, ask me", why)
        same = ("--action", "ready,merge", "--until", until, "--runs", "2")
        run("pre-approve", PR, OTHER_PR, "--quote", SAID, *same)
        for grant in self.grants().values():
            assert grant is not None
            self.assertEqual((grant.action, grant.until, grant.runs), ("merge,ready", until, 2))

    def test_without_an_open_offer_on_every_pr_the_names_are_needed(self) -> None:
        self.said(SAID, timedelta(minutes=5))
        self.offer(PR, after=timedelta(minutes=10))
        self.refusal(PR, "--quote", SAID)  # my words came before the offer
        self.said(SAID, timedelta(minutes=20))
        self.refusal(PR, OTHER_PR, "--quote", SAID)  # one was never offered
        run("pre-approve", PR, "--revoke")
        self.refusal(PR, "--quote", SAID)  # taken back
        self.offer(PR, after=timedelta(minutes=12), extra=("--until", "1h"))
        self.refusal(PR, "--quote", SAID)  # its time has passed

    def test_words_that_are_not_mine_in_the_orchestrator_never_count(self) -> None:
        self.offer(PR)
        self.said(SAID, timedelta(minutes=5))
        phone = approvals.Speaker(phone=frozenset({activity.prompt_hash(SAID)}))
        with mock.patch.object(events, "speaker", return_value=phone):
            self.refusal(PR, "--quote", SAID)
        with mock.patch.multiple(ledger.STORE, caller_window="exporter", orchestrator="orchestrator"):
            self.assertIn("another window", self.refusal(PR, "--quote", SAID))
        self.assertIsNone(self.grants()[PR])

    def test_the_words_must_stand_in_a_session_of_the_orchestrators_folder(self) -> None:
        self.offer(PR)
        self.said(SAID, timedelta(minutes=5))
        repos = Path(self.tmp.name) / "repos"
        with (
            mock.patch.object(claude_state, "PROJECTS_DIR", Path(self.tmp.name) / "projects"),
            mock.patch.object(ledger.STORE, "orchestrator_dir", str(repos)),
        ):
            for workdir, counts in ((repos / "exporter", False), (repos, True)):
                there = claude_state.transcript_path(str(workdir), "s1")
                there.parent.mkdir(parents=True)
                there.write_text(self.transcript.read_text())
                self.approving_in(agent_state.CallingSession("claude", 4242, there, True))
                with self.subTest(workdir=workdir):
                    if counts:
                        run("pre-approve", PR, "--quote", SAID)
                    else:
                        self.assertIn("another window", self.refusal(PR, "--quote", SAID))
        self.assertIsNotNone(self.grants()[PR])

    def test_a_refusal_asks_one_question_that_a_bare_yes_answers(self) -> None:
        self.said("fine, go ahead", timedelta(minutes=5))
        why = self.refusal(PR, OTHER_PR, "--quote", "fine, go ahead", "--runs", "2", "--until", "8h")
        self.assertIn("in this same reply", why)
        question = next(line.strip() for line in why.splitlines() if line.strip().startswith("May bosun"))
        for part in (f"merge {PR}, {OTHER_PR} until ", "up to 2 run(s)", "without asking you again?"):
            self.assertIn(part, question)
        self.said("what else?", timedelta(minutes=116), question)
        self.said("yes", timedelta(minutes=118))
        command = why.rsplit("Once I say yes: bosun ledger ", 1)[1].replace("<my words>", "yes")
        run(*shlex.split(command))
        for grant in self.grants().values():
            assert grant is not None
            self.assertEqual((grant.action, grant.runs), ("merge", 2))

    def test_the_question_holds_each_offers_own_terms(self) -> None:
        first, second = self.two_offers()
        why = self.refusal(PR, OTHER_PR, "--quote", "words I never typed")
        self.assertEqual(why.count("May bosun"), 1)
        for item_id, until in ((PR, first), (OTHER_PR, second)):
            self.assertIn(f"--until {until} --runs 3", why)
            self.assertIn(f"pre-approve '{item_id}' --quote", why)


class PureTest(unittest.TestCase):
    def test_live_grant_and_requeue(self) -> None:
        at = datetime(2026, 12, 5, 12, tzinfo=UTC)
        grant = approvals.Grant(
            at.isoformat(), YES, "merge", (at + timedelta(hours=8)).isoformat(), 2, at.isoformat(), "", True
        )
        entry = {"at": grant.at, "event": approvals.PRE_APPROVED, "note": YES, **approvals.grant_entry(grant)}
        item: dict[str, Any] = {"id": PR, "kind": "my-pr", "history": [entry]}
        self.assertEqual(approvals.live_grant(item, at + timedelta(hours=1)), grant)
        self.assertIsNone(approvals.live_grant(item, at + timedelta(hours=9)))
        item["history"].append({"at": grant.at, "event": approvals.PRE_APPROVAL_REVOKED})
        self.assertIsNone(approvals.live_grant(item, at + timedelta(hours=1)))
        merge = {"at": grant.at, "event": approvals.AUTO_APPROVED, "action": f"run: {MERGE}"}
        after = (at + timedelta(minutes=5)).isoformat()
        self.assertIsNotNone(approvals.requeue_problem({"history": [merge]}, after))
        for ended in (approvals.APPROVAL_FAILED, approvals.QUEUE_DROPPED):
            history = {"history": [merge, {"event": ended}]}
            self.assertIsNone(approvals.requeue_problem(history, after))
            self.assertIsNotNone(approvals.requeue_problem(history, grant.at))  # the report from before
        self.assertIsNone(approvals.requeue_problem({"history": []}))


if __name__ == "__main__":
    unittest.main()
