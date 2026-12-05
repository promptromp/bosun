# Approval replies: an eval set

What the orchestrator should take my reply to a plan to approve, item by item. Its instructions say how
(`orchestrator/policy.md`, "Outward calls"). The code checks only that the quote is my words, typed after the
proposal (`lib/approval_words.py`), so these cases measure the judgment itself.

`cases.jsonl` holds one case per line:

- `id`: a short kebab-case name.
- `plan`: the items shown under **Needs your approval**, each with `n` (its number in the plan), `item` (the
  ledger id) and `action` (the exact call).
- `reply`: my reply, as typed or dictated.
- `expect`: for each item's number, `"yes"` (approved: record it and make the call), `"no"` (not approved:
  leave it pending, or do what the reply says instead) or `"ask"` (unclear: ask me before anything).
- `source`: `real` for a reply I actually gave (the item names rewritten as fiction), `made` for one written
  to test a rule.
- `note`: why, in one line.

There is no runner yet: add the cases as they come up (a reply the orchestrator misread, or one bosun refused
that it should have taken), and a runner can replay them against the real orchestrator later, as
`tests/llm/free_text.py` does for its cases.
