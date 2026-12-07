## Pando driver

<!-- d10e: auto-prune -->
<!-- Copier-vendored from the agentic-engineering-template — do NOT edit
     here; change it in the template and pull via `copier update`. The
     auto-prune marker above lets `disambiguate prune` remove this term
     from a repo that never links it. -->

The **Pando driver**, named after [Pando](pando.md),
is the set of hooks installed into the [LLM agent](llm-agent.md)'s
[LLM harness](llm-harness.md) that steers one [agent session](agent-session.md):
the hooks keep the session's conversation going. A session that a
Routine starts installs them and works until the driver's checks pass.

_Avoid_: session model, steering model
