---
name: extract-preferences
description: Turn decision records into preference rules — confirm, flag drift, or propose. Use when ingesting a decision session, on request to extract preferences, or before compacting a set never extracted into.
---

# Extracting preference rules from decision records

> Copier-vendored from the agentic-engineering-template decision-memory
> subtemplate — do NOT edit it in the store repo;
> change it in the template and pull via `copier update`.

`decisions/` records what happened; the active preference set
(`preferences.json`, rendered to the injected `preferences.txt`) tells
the next session what to expect. Extraction connects the two. Until it runs
every record lands `prediction_stream: cold`, because no rule was there
to drive a prediction.

Run this before `compact-preferences` on a store never extracted into —
the compaction replay gate cannot measure a rule set no record was
scored against.

**The watermark is a commit.** Every pass ends with `pref-extract:`, so
the scope is everything recorded since the last one. Two consequences:

- **A missed pass is not lost.** The watermark is simply older and this
  pass picks those records up too — read the scope before assuming it
  is only your session's.
- **The first pass needs no special mode.** No `pref-extract:` anywhere
  means the watermark is the start of the corpus.

**An empty pass still commits.** A pass that finds nothing produces no
proposal and no counter bump, so a watermark keyed on those would stall
whenever extraction legitimately had nothing to say.

**Scope is not evidence.** Scope — what you must act on — is the
records since the watermark. Evidence — what you may reason from — is
the whole corpus, shipped as `history`.

**The pass runs in a sub-agent of its own.**
The session that recorded the records spawns it on the session branch,
and the sub-agent sees the records, not the conversation.
If you are that session, hand the sub-agent the branch and no summary of the conversation.
If you are the sub-agent, reason from the store alone.

## Invariants

CI rejects the PR if any of these break.

- **`decisions/` is read-only here.** Extraction never modifies,
  deletes or renames a record; there is no carve-out.
- **Merging is not promotion.** Agents write candidates to
  `proposals/`. A rule enters the active set only by promotion
  (`docs/conventions.md` § Promotion).
  This skill touches the active set only for
  `pref-confirm` counter bumps.
- **One outcome per pattern.** Confirm, flag drift, or propose — never
  two, never a silent overwrite of a rule the records contradict.
- **The pass commit follows the session's records.** A PR adding
  records must contain a `pref-extract:` commit with no record added
  after it; a record landing later is one the pass never saw. CI checks
  positionally.
  The promotion session that puts this pass's candidates to the
  principal records after the pass, on the same PR, each record marked
  `"promotion_session": true`. CI exempts those records: they are
  verdicts on the pass's candidates and need no second extraction pass.

## Procedure

Run from the repo root on the session branch whose records you are
ingesting — this is a step in that PR, not a separate branch. Fetch
`main` first so the watermark walk sees every pass that has landed.

### 1. Size and build the batch

```bash
python .github/store/extraction.py status
python .github/store/extraction.py batch --out /tmp/batch.json
```

`scope` is everything since the watermark; `history` is what earlier
passes covered; `watermark` names the commit walked back to, or `null`
on an untouched corpus.

A scope larger than your own session means an earlier one merged
without a pass. Cover them all.

Work the four queues in order — the order is the evidence ranking:

1. **`corrections`** — a `"N, but actually because…"` ruling. The
   decider stated their own reason where the model guessed wrong, so
   this is the one place the corpus carries a reason nobody inferred.
   Process first and let it reshape how you read the rest.
2. **`misses`** — the prediction was wrong. Every miss must refine a
   rule, split one covering two conditions, or spawn a candidate. A
   miss that does none is written down as unexplained — a state, not a
   silence, and the seed of the next pass.
3. **`refinements`** — `refined` and `near-tie` outcomes. The rule was
   directionally right and incomplete. Usually wording or condition.
4. **`confirmations`** — clean hits. Counter bumps, and the evidence a
   rule is earning its tokens.

### 2. Find the patterns

Read `history` before writing anything. A single record cannot
distinguish a principle from a one-off, and two records from one
session agreeing is one data point — **cross-session repetition is the
evidence**. A pattern appearing once here and twice in `history` is a
three-record pattern.

Compare each candidate against the current `preferences.json` and
everything in `proposals/`: a rule proposed on an earlier branch and
not yet promoted is not a new discovery.

Cite a rule by its id, never by its text.
Every rule in `preferences.json` carries an `id`,
and `preferences.txt` prints it before the colon on the rule's line.
In a proposal, a drift flag or a PR description,
write a reference as `[[<id>]]` — for example `[[failure-noticed]]`.
A proposal or a drift flag may cite an active or a retired id;
the guards fail a reference to any other id.
Grammar and retired list: `docs/conventions.md` § Rule ids.

### 3. Classify — exactly one outcome each

**a) Matches an existing rule → confirm.**
The recorder raises the rule's counter and date,
and commits and pushes the change, one commit per rule:

```bash
python tools/record.py confirm-rule --id no-new-infra
```

Add `--independent` when the rule did not cite itself into the slot that was chosen
(`docs/conventions.md` § Active preference set, counter semantics).
Never edit `preferences.json` by hand for a confirmation.
CI validates the math: increment by exactly 1, rule text unchanged,
render in sync.

Do **not** bump on a record in `rule_driven_acceptances` — there the
rule cited itself into the prediction slot and that slot was chosen, so
the recommendation caused the choice it would be credited with
predicting. Zero independent evidence.

**b) Contradicts an existing rule → flag drift.** Never rewrite the
rule. Write down the contradicting records, and a choice between conditionalizing it
(holds, but only under a condition the records now show) and retiring
it (the principle changed).
The recorder names the rule in the file's head, stores the text as
`proposals/<YYYY-MM-DD>-drift-<slug>.md`, and commits and pushes it:

```bash
python tools/record.py drift --id no-new-infra --slug solution-shape \
  --summary "infrastructure rule mispredicts solution shape (3 records)" \
  --from /tmp/drift.md
```

The choice belongs to the human merging the PR. Present it as a
decision, not a recommendation dressed as one.

**c) Genuinely new → propose.** One
rule per file, conditional and falsifiable: a condition, an outcome,
and a way to be wrong.
Write the text to a file outside the store.
The recorder stores it as `proposals/<YYYY-MM-DD>-<slug>.md`,
and commits and pushes it:

```bash
python tools/record.py propose --rule "prefers the simplest solution that solves the actual problem" \
  --slug simplest-solution --from /tmp/proposal.md
```

If you cannot state what would falsify it, it is an observation, not a
rule.

Propose an id for it too —
one lowercase word or several joined by hyphens, at most 24 characters,
neither active nor retired —
and cite any rule it builds on as `[[<id>]]`.

A pattern that adds evidence to a rule already waiting in `proposals/` changes that file.
Edit it in place, then commit and push the change with the recorder:

```bash
python tools/record.py propose --rule "simplest-solution gains a third session" \
  --proposal proposals/2026-07-25-simplest-solution.md
```

**d) A later rule keeps beating an earlier one → propose a reorder.**
Rule order is priority — earlier wins. The batch's `conflict_tally`
counts decided contests between current rules (the chosen option's
cited rules beat the cited rules of options the decider declined). An
entry with `order_violation: true` says the evidence disagrees with
the order.
Write a proposal that names the pair by their ids, the counts, and the records behind them,
and pass it to the recorder with a slug that starts with `reorder-`:

```bash
python tools/record.py propose --rule "move machine-checks above simplest-shape (3 contests, 3 wins)" \
  --slug reorder-machine-checks --from /tmp/reorder.md
```

A human reorders the set under the carve-out label; this pass never
moves a rule.

### 4. Close the pass

The pass commit follows every record of the session and every
proposal, drift flag and counter bump.
The promotion session's marked records and its `pref-promote:` commits
follow the pass commit.
Close the pass with the recorder,
which writes the `pref-extract:` commit and pushes it:

```bash
python tools/record.py extract --summary "4 records — 1 proposal, 1 unexplained" \
  --body "<detail>"
```

The commit is empty, because a pass that found nothing must still move the
watermark. Put the detail in the body — records covered, what was
found, what was left unexplained. Nothing parses it; it is for whoever
reads the log.

This commit must come **after** every record of the session.
The promotion session that follows this pass marks its records
`"promotion_session": true`; CI fails any other record added after it.

### 5. Write the rest of the PR description

- what was found, per queue, with counts;
- every proposal and drift flag, and the records behind each;
- every unexplained miss, named — a pass that explains nothing is a
  legitimate result and must be visible as one;
- the counter bumps, and separately the rule-driven acceptances
  deliberately NOT counted.

Merging is promotion only for the `pref-confirm` bumps. Proposals and
drift flags land as files.
Each rule promoted from them lands as a `pref-promote` commit (`docs/conventions.md` § Promotion).

## Afterwards

A set that has just grown is a candidate for compaction, not an
obligation. Check the budget:

```bash
python .github/store/budget.py
```

Compact when the budget workflow says compression is due, through
`compact-preferences`.
