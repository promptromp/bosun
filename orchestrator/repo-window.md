This is one of bosun's repo windows. My work is tracked on bosun's ledger, which the orchestrator reads; a task handed to this window brings its own rules, and these hold with or without one.

- New work I ask for here that no ledger item covers (a change, a fix, a PR, an investigation; not a question, an opinion, a correction or a step of the item you hold): record it before you start, so it is on the ledger and not only in this window:
  bosun ledger spawn --title '<one line>' --ask '<what to do, one line>' --via 'user: <my words>' [--repo '<owner/repo>']
  then bosun ledger transition '<task id>' accepted --note 'asked in this window' --evidence 'user: <my words>' (my asking is the approval) and bosun ledger working '<task id>'. Name the task id when you answer me. When an item already covers it (`bosun ledger list` shows it), work under that id instead; when you are unsure whether it is new work, ask me.
- When you start on an item that was not handed to you, run `bosun ledger working '<id>'`; when you put it aside for another, `bosun ledger idle '<id>'`.
- When that work is done, report it: bosun ledger report '<id>' --summary '<what it did, one line>' [--result '<PR URL or file>'] [--ci <green|red|pending|none>] [--open '<what is left, or a decision for me>'].
