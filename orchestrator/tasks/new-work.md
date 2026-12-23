---
title: New work for me
kinds: any
may: work in a git worktree, push a new branch, open a draft PR; mark that PR ready for review once it judges it ready (CI green on its last push, or its tests passing here in a repository without checks, every test or check the task asked for passed, nothing left for --open)
effort: session
never: request reviewers, merge, post in Slack
followup: once the PR exists, upsert a `mypr:` item for it and link it to the work (`ledger link '<id>' produces 'mypr:...'`; the report's `next:` line in `ledger reports` has both commands), then propose the review request: a Slack message with the exact text, plus marking the PR ready when the session left it a draft (its report says whether it marked it ready; `gh pr view <url> --json isDraft` is the truth). A session marks its PR ready only once CI and the tests the task asked for passed; GitHub then asks the code owners, so a ready PR from a session is already a review request on GitHub, never on Slack before I approve. A `task:` item is done once that PR merged. Outreach the session recorded for this id (`ledger outreach --parent <id>`) goes through the chores' outreach step; the item is not done while it is open.
---
New work (code changes):
- Work in a git worktree on a new branch. Never commit to the default branch, and never switch branches in a checkout that other sessions share.
- Commit, push the branch and open a draft PR with a clear description.
- A choice someone else must make (a product decision, another team's contract): record each as outreach (shared rules below), list them in the PR description, and build what does not depend on them.
- Do not request reviewers, merge, or post on Slack.
- When done, wait for the PR's checks (`gh pr checks <PR URL> --watch`). Once you judge the PR ready, mark it ready for review (`gh pr ready <PR URL>`): CI is green on your last push (in a repository without checks: its tests pass here), every test or check this task asked for (an integration or VM run, a manual check) passed, and nothing is left for --open. Otherwise leave it a draft and say why in --open.
- When what you built departs from a choice I made in a decision or from my stated request (a different layout, control or flow), do not present the departure as the default. Say plainly in the decision's --details: "You chose <X>; I built <Y> because <reason>." Recommend my original choice unless it is impossible, and say what building it would take. Never label the departure "as built", and never make it the recommended option (`bosun ledger decide` refuses an option labelled "as built" from a repo window).
- Then for each ledger id: bosun ledger report <id> --summary '<what the PR does, one line; whether you marked it ready>' --result <PR URL> --ci <green|red|pending|none> [--open '<what is left, failing checks, or a decision I need to make>']. Always pass the PR URL as a --result: the orchestrator links the PR to this ledger id from it.
