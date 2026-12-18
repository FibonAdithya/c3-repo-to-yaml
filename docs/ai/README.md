# AI working notes

Everything in this directory was written by a coding agent during development: the design spec in `specs/` and the
implementation plan in `plans/`.

**These are not the source of truth.** They record what was intended at the time of writing and are not updated as
the code changes. Where a file here disagrees with the code or with the documents that `AGENTS.md` lists as
authoritative, those win.

They are kept because the reasoning behind a decision is often more useful than the decision, and that reasoning is
not recoverable from a diff.

Two known differences from the code:

- The spec ends with a section of corrections from the plan audit. Read that section before the body.
- The plan's Task 7 expects CORAL's heartbeat actions without `reflect`. CORAL's code keeps `reflect`, and so does the
  reader.

Agents writing a new spec or plan put it here: design specs in `specs/`, implementation plans in `plans/`, named
`YYYY-MM-DD-<topic>.md`. Never in another directory.
