## Pando driver

<!-- d10e: auto-prune -->
<!-- Copier-vendored from the agentic-engineering-template — do NOT edit
     here; change it in the template and pull via `copier update`. The
     auto-prune marker above lets `disambiguate prune` remove this term
     from a repo that never links it. -->

The **Pando driver** is the set of hooks installed into the
[LLM agent](llm-agent.md)'s [LLM harness](llm-harness.md) that steers
one [agent session](agent-session.md): the hooks keep the session's
conversation going. When [Pando](pando.md) creates a waybill order, a
Routine starts a session that installs them, and the session works
until the driver's checks pass.

_Avoid_: session model, steering model
