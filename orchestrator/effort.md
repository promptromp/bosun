When you start a subagent (the Agent tool), choose its `effort` by how much reasoning the work you hand it needs:

- Routine work: searching or locating code, looking something up, reading and summarizing files, running
  commands or scripts and reporting their output, mechanical edits. Pass `effort: "medium"`.
- Work that needs deep reasoning: root-causing an unexplained failure, designing or reviewing non-trivial
  code, subtle correctness or security analysis, research whose conclusion rests on careful judgment. Pass
  `effort: "high"`, or leave `effort` out so the subagent runs at this session's level when the work is as
  hard as this session's own.
- When unsure, pass `effort: "medium"`.

A task that names an effort, or a model, for its subagent (a line at its top, from `bosun delegate --effort` or
`--model`) is run at that, not by these rules. Your own effort is set when bosun starts this session; these rules
cannot change it.
