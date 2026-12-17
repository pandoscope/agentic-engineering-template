"""The workflows a generated project ships: template updates, the lint
job and its drift check, and the org plumbing (labels, board, tickets).
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from tests.conftest import PROJECT_ROOT as ROOT
from tests.gate_support import gate_aggregate
from tests.render_support import check_file_contents, render_answers


def test_github_forge_ships_template_update_workflow(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """GitHub forge: scheduled copier-update workflow rendered verbatim."""
    dst_path = render_answers(tmp_path, base_answers, "updater-github")

    check_file_contents(
        dst_path / ".github" / "workflows" / "template-update.yml",
        [
            "workflow_dispatch",
            "copier update",
            "--defaults --trust --skip-tasks",
            "copier-template-extensions",
            # --skip-tasks skips the post-stamp glossary prune; the
            # workflow runs the same script explicitly or every update
            # ships orphans (#203).
            "bash scripts/ci/prune_glossary.sh || true",
            "actions/create-github-app-token",
            "RELEASE_BOT_CLIENT_ID",
            "RELEASE_BOT_PRIVATE_KEY",
            "chore/template-update-",
            # GitHub expressions must survive rendering (file is not Jinja).
            "${{ steps.app-token.outputs.token }}",
            # The ticket gate's designed escape reaches the PR that needs
            # it: the label is bootstrapped (this PR may be delivering
            # labels.toml's entry) and applied at creation.
            "gh label create automated",
            "--label automated",
            # A stale update PR is joined, never closed: the new release
            # lands as a commit on it and the PR is refreshed in place,
            # so conflict resolutions on the branch survive (#137).
            "Skip on a current update PR, join a stale one",
            'gh pr edit "$EXISTING_PR"',
        ],
    )


def test_template_update_seeds_the_drift_baseline_after_the_prune(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The update workflow skips tasks, so it runs the seed itself (#269).

    A consumer's first update with the drift hook then lands with its
    baseline in the same PR instead of a red prek job.
    """
    dst_path = render_answers(tmp_path, base_answers, "update-seeds-baseline")
    workflow = (dst_path / ".github" / "workflows" / "template-update.yml").read_text()

    prune = workflow.index("bash scripts/ci/prune_glossary.sh || true")
    seed = workflow.index("bash scripts/ci/drift_baseline.sh || true")
    assert prune < seed


def test_forgejo_forge_ships_no_github_workflow(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Forgejo forge: no .github directory — the updater is GitHub-only."""
    answers = {
        **base_answers,
        "agentic_forge": "forgejo",
        "agentic_forgejo_host": "git.example.com",
    }
    dst_path = render_answers(tmp_path, answers, "updater-forgejo")

    assert not (dst_path / ".github").exists()


def test_github_forge_ships_notify_sessions_manifest_workflow(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """GitHub forge: the sessions-marker notify workflow is vendored.

    Vendored unconditionally because its path filter makes it inert in
    any repo without a `.pandoscope-sessions` marker; the marker itself
    stays a per-repo opt-in the template never stamps.
    """
    dst_path = render_answers(tmp_path, base_answers, "notify-github")

    check_file_contents(
        dst_path / ".github" / "workflows" / "notify-sessions-manifest.yml",
        [
            'paths: [".pandoscope-sessions"]',
            "event_type=sessions-marker-changed",
            "runs-on: ubuntu-latest",
            # GitHub expressions must survive rendering (file is not Jinja).
            "${{ vars.RELEASE_BOT_CLIENT_ID }}",
            "${{ secrets.RELEASE_BOT_PRIVATE_KEY }}",
        ],
    )
    assert not (dst_path / ".pandoscope-sessions").exists(), (
        "the marker is a per-repo opt-in, never stamped by the template"
    )


def test_lint_workflow_guards_vendored_template_drift(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Hand-editing a template-vendored file must turn CI red.

    The lint workflow recopies the STAMPED template version (the
    `_commit` in the answers file) and fails on any diff — a
    local-modification check, orthogonal to the being-behind drift the
    template-update weekly audit covers. Rendered even without prek,
    like the conflict-marker job: both guard the template contract. The
    template repo itself carries no answers file, so the job skips
    cleanly there. CLAUDE.md is judged like every other stamped file
    (#213 ruling: fail loudly, never exempt silently); --overwrite only
    gets a terminal-less runner past copier's prompt to that verdict.
    """
    for precommit in ("prek", "none"):
        answers = {**base_answers, "agentic_precommit": precommit}
        dst_path = render_answers(tmp_path, answers, f"lint-drift-{precommit}")

        check_file_contents(
            dst_path / ".github" / "workflows" / "lint.yml",
            [
                "copier recopy",
                '--defaults --trust --skip-tasks --overwrite --vcs-ref "$stamped"',
                "copier-template-extensions",
                # Recopy resurrects the terms the stamp pruned; the drift
                # job prunes again so a converged glossary is not drift
                # (#203).
                "bash scripts/ci/prune_glossary.sh || true",
                "awk '$1 == \"_commit:\" {print $2}'",
                "not a stamped repo",
                "git status --porcelain",
                "template-owned",
            ],
        )


def test_github_forge_ships_lint_workflow_with_prek_job(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """GitHub forge + prek: lint workflow with marker check and prek jobs."""
    dst_path = render_answers(tmp_path, base_answers, "lint-github-prek")

    check_file_contents(
        dst_path / ".github" / "workflows" / "lint.yml",
        [
            "pull_request",
            "cancel-in-progress: true",
            "git grep -nE",
            "::error::",
            ":!.agents/skills",
            "uvx prek run --all-files --show-diff-on-failure",
            "astral-sh/setup-uv",
            # GitHub expressions must survive Jinja rendering.
            "${{ github.ref }}",
            # commitlint resolves the `extends` preset from the repo
            # directory, so the preset is installed there — a cache-only
            # `npx -p` install dies with MODULE_NOT_FOUND (#137). The
            # version is the hook's, pinned in test_generate_hooks.
            "npm install --no-save --no-audit --no-fund @commitlint/cli@",
            "npx --no-install commitlint --config commitlint.config.mjs",
        ],
    )


def test_lint_workflow_without_prek_keeps_marker_check(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """agentic_precommit=none: marker check stays (guards the updater
    contract), the prek job is omitted."""
    answers = {**base_answers, "agentic_precommit": "none"}
    dst_path = render_answers(tmp_path, answers, "lint-github-none")

    check_file_contents(
        dst_path / ".github" / "workflows" / "lint.yml",
        ["git grep -nE", "::error::"],
        unexpect_strs=["prek"],
    )


def test_prek_bootstrap_rendered_and_wired(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Template#53: prek enforcement ships with every prek-enabled render.

    Copier's generation-time `prek install` task does not survive a fresh
    `git clone`, so remote agent sessions need a SessionStart bootstrap.
    """
    dst_path = render_answers(tmp_path, base_answers, "prek-bootstrap")

    assert (dst_path / "scripts" / "ensure-prek.sh").exists()
    settings = json.loads((dst_path / ".claude" / "settings.json").read_text())
    commands = [
        hook["command"]
        for group in settings["hooks"]["SessionStart"]
        for hook in group["hooks"]
    ]
    assert any("ensure-prek.sh" in command for command in commands)
    check_file_contents(
        dst_path / "AGENTS.md",
        expected_strs=["prek run --all-files", "chore(stub):"],
    )


def test_precommit_none_omits_prek_bootstrap(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    answers = {**base_answers, "agentic_precommit": "none"}
    dst_path = render_answers(tmp_path, answers, "prek-bootstrap-none")

    assert not (dst_path / "scripts" / "ensure-prek.sh").exists()
    settings = json.loads((dst_path / ".claude" / "settings.json").read_text())
    commands = [
        hook["command"]
        for group in settings["hooks"]["SessionStart"]
        for hook in group["hooks"]
    ]
    assert not any("ensure-prek.sh" in command for command in commands)


# ------------------ org plumbing: labels + board auto-add ------------------


def test_github_forge_ships_label_config_and_sync_workflow(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Labels are config-as-code so the taxonomy is one file, not seven
    clicked-in sets that drift."""
    dst_path = render_answers(tmp_path, base_answers, "labels-github")

    check_file_contents(
        dst_path / ".github" / "labels.toml",
        [
            # Triage taxonomy — the evidence store's `triage` values, so a
            # record and its ticket classify the same way.
            "code-bug",
            "doc-bug",
            "expectation-bug",
            "feature",
            # The quarantine lane's marker (agentic-engineering-template#62).
            "needs-human-review",
            # Kept deliberately: these are what Dependabot applies.
            "dependencies",
            "github_actions",
        ],
    )
    check_file_contents(
        dst_path / ".github" / "workflows" / "labels.yml",
        [
            # Only fires when the taxonomy itself changes.
            ".github/labels.toml",
            "workflow_dispatch",
            "LABELS_TOKEN",
        ],
    )


def test_label_sync_is_skipped_rather_than_failed_without_its_token(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A repo that never sets the org secret must not show a permanently
    red workflow — but the job has to be visibly SKIPPED, never a silent
    green, or the absence of the sync reads as a successful sync."""
    dst_path = render_answers(tmp_path, base_answers, "labels-guard")

    check_file_contents(
        dst_path / ".github" / "workflows" / "labels.yml",
        ["if: ${{ vars.LABELS_SYNC_ENABLED == 'true' }}"],
    )


def test_github_forge_ships_board_auto_add_workflow(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """GitHub's built-in auto-add is plan-limited to one repository, so
    the board is populated by an action instead."""
    dst_path = render_answers(tmp_path, base_answers, "board-github")

    check_file_contents(
        dst_path / ".github" / "workflows" / "add-to-project.yml",
        [
            "actions/add-to-project",
            # The repo-scoped GITHUB_TOKEN cannot write to an org-level project;
            # the release bot's token can (#305).
            "steps.app-token.outputs.token",
            "vars.PROJECT_BOARD_URL",
            # Fork PRs carry no secrets under `pull_request`; the base-context
            # event is what makes the token reachable. Safe here only because
            # nothing checks out PR code.
            "pull_request_target",
        ],
    )


def test_board_items_go_through_the_release_bots_token(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The release bot's installation token adds the board items,
    narrowed to organization Projects: write.
    The job skips until the org has a board and a release bot (#301)."""
    dst_path = render_answers(tmp_path, base_answers, "board-bot")
    rendered = (dst_path / ".github" / "workflows" / "add-to-project.yml").read_text()

    assert "actions/create-github-app-token" in rendered
    assert "app-id: ${{ vars.RELEASE_BOT_CLIENT_ID }}" in rendered
    assert "private-key: ${{ secrets.RELEASE_BOT_PRIVATE_KEY }}" in rendered
    assert "permission-organization-projects: write" in rendered
    assert "github-token: ${{ steps.app-token.outputs.token }}" in rendered
    assert "vars.RELEASE_BOT_CLIENT_ID != ''" in rendered
    assert "PROJECT_BOARD_TOKEN" not in rendered


def test_github_forge_ships_ticket_close_dispatch(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The session-memory store closes a thread when its ticket closes,
    and it cannot hear another repository's events — so every stamped
    repo reports its own closes. The store's location is an org-level
    variable, never baked in at stamping time: the rendered file must
    name no org's store."""
    dst_path = render_answers(tmp_path, base_answers, "ticket-closed")

    check_file_contents(
        dst_path / ".github" / "workflows" / "ticket-closed.yml",
        [
            "repos/${STORE}/dispatches",
            "event_type=ticket-closed",
            # The dispatch crosses repositories, which the repo-scoped
            # GITHUB_TOKEN cannot do. The release-bot app signs instead
            # of a PAT: its key already reaches every stamped repo and
            # never expires.
            "actions/create-github-app-token",
            "RELEASE_BOT_PRIVATE_KEY",
            # The minted token reaches the store repo alone.
            "repositories: ${{ steps.store.outputs.name }}",
            # Unset store variable -> visibly SKIPPED, never silent green.
            "if: ${{ vars.SESSION_MEMORY_REPO != '' }}",
        ],
    )
    content = (dst_path / ".github" / "workflows" / "ticket-closed.yml").read_text()
    assert "session-memory" not in content.replace("session-memory store", "")


def test_forgejo_forge_ships_no_github_org_plumbing(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """Both workflows are GitHub-specific: `labels` targets the GitHub
    API and Projects V2 has no Forgejo counterpart."""
    answers = {
        **base_answers,
        "agentic_forge": "forgejo",
        "agentic_forgejo_host": "codeberg.org",
    }
    dst_path = render_answers(tmp_path, answers, "no-plumbing-forgejo")

    assert not (dst_path / ".github").exists()


def test_consumers_are_told_about_a_release_rather_than_polling_for_it(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A weekly poll means a template release reaches a consumer up to
    seven days later — a timer catching up, not a mechanism. The cron
    stays as the backstop: it is what makes a FAILED dispatch survivable,
    and it covers repos stamped after the fan-out already ran.
    """
    dst_path = render_answers(tmp_path, base_answers, "dispatch-trigger")

    check_file_contents(
        dst_path / ".github" / "workflows" / "template-update.yml",
        [
            "repository_dispatch:",
            "types: [template-released]",
            'cron: "17 5 * * 1"',
            "workflow_dispatch:",
        ],
    )


def test_the_weekly_run_fails_loudly_when_the_repo_is_behind(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """A green weekly run must mean "on the latest template", not "the
    workflow executed". Being quietly behind is the state the whole
    updater exists to prevent, and it is invisible otherwise.

    Only on `schedule`: the cron is the auditor. A dispatch that fails
    is already visible to whoever triggered it.
    """
    dst_path = render_answers(tmp_path, base_answers, "update-audit")
    workflow = (dst_path / ".github" / "workflows" / "template-update.yml").read_text()

    assert "github.event_name == 'schedule'" in workflow
    # Both drift causes are named, because the remedy differs: merge the
    # PR, versus go and look at why the fan-out never arrived.
    assert "has not been merged" in workflow
    assert "did not reach this repo" in workflow
    assert "::error::" in workflow


def _effective_contents_permission(workflow: dict, job: dict) -> str | None:
    """What `contents` scope a job actually gets.

    A job-level `permissions:` block replaces the workflow-level one
    outright, and either block sets every permission it does not name
    to `none` — so the answer is one lookup in whichever block is
    nearest, and an absent block means the default (write on a push
    into the repo, read on a fork), which always covers checkout.
    """
    block = job.get("permissions", workflow.get("permissions"))
    if block is None:
        return "default"
    if isinstance(block, str):  # `permissions: read-all` / `write-all`
        return block
    return block.get("contents")


def test_every_workflow_that_checks_out_may_read_the_repository():
    """`permissions:` is a replacement, not an addition — naming one
    scope silently revokes the rest. gate-rerun.yml named only
    `actions: write`, so `actions/checkout` met a token with no
    `contents` scope and every run died on "Repository not found"
    before the janitor's first line ran (#253).

    The check covers the class rather than that one file: any workflow
    that checks the repository out needs the scope to read it.
    """
    stamped = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    assert stamped, "no stamped workflows found"

    for path in stamped:
        workflow = yaml.safe_load(path.read_text())
        for name, job in workflow.get("jobs", {}).items():
            steps = job.get("steps") or []
            if not any(
                "actions/checkout" in str(step.get("uses", "")) for step in steps
            ):
                continue
            granted = _effective_contents_permission(workflow, job)
            assert granted in ("read", "write", "read-all", "write-all", "default"), (
                f"{path.name} job '{name}' checks out the repository but is "
                f"granted contents: {granted!r}"
            )


def test_github_forge_ships_the_merge_bot(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """#260: the bot judges with the aggregate and merges as the
    release bot. The repo-private and switch conditions travel as env,
    so a run that does nothing says why. #406: it fires on the
    completion of a run at a PR head, which `on_pr_completion` pins."""
    dst_path = render_answers(tmp_path, base_answers, "merge-bot")
    check_file_contents(
        dst_path / ".github" / "workflows" / "bot-merge.yml",
        [
            "workflow_run",
            "actions/create-github-app-token",
            "RELEASE_BOT_CLIENT_ID",
            "RELEASE_BOT_PRIVATE_KEY",
            "REPO_PRIVATE: ${{ github.event.repository.private }}",
            "BOT_MERGE_ENABLED: ${{ vars.BOT_MERGE_ENABLED }}",
            "check_gate.py merge",
        ],
        unexpect_strs=["{%", "{{ agentic"],
    )


def test_the_merge_bot_reads_the_central_keywords_to_close_tickets(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """#386: GitHub left open the tickets of a PR that the bot merged.
    The job closes them itself, from the CLOSES and FIXES lines that the
    central keyword file defines, and its comment says why."""
    dst_path = render_answers(tmp_path, base_answers, "merge-bot-tickets")
    check_file_contents(
        dst_path / ".github" / "workflows" / "bot-merge.yml",
        [
            "REFERENCE_KEYWORDS: .github/reference-keywords.json",
            "agentic-engineering-template#386",
        ],
        unexpect_strs=["{%", "{{ agentic"],
    )


def test_the_gate_rerun_may_read_pull_requests(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """#397: the re-run looks up the pull requests on a stale run's head
    (#389), and a token without the scope is refused that read. Every
    run then fell into the fallback, and the closed pull request's gate
    runs were re-run as before. The rendered workflow and this repo's
    stamp both grant the read."""
    dst_path = render_answers(tmp_path, base_answers, "gate-rerun")
    rendered = dst_path / ".github" / "workflows" / "gate-rerun.yml"
    stamped = ROOT / ".github" / "workflows" / "gate-rerun.yml"

    for path in (rendered, stamped):
        workflow = yaml.safe_load(path.read_text())
        assert workflow["permissions"].get("pull-requests") == "read", path


# #406: no gate job waits for other runs. Each reacts to the request or
# the completion of a workflow run at a PR head, which GitHub announces
# as a `workflow_run` event, and judges once.


def _triggers(workflow: dict) -> dict:
    """The `on:` mapping; YAML 1.1 reads a bare `on` key as True."""
    return workflow.get("on", workflow.get(True))


def assert_reacts_to_pr_runs(workflow: dict, workflows: list[str], types: list[str]):
    """The workflow fires on `workflow_run` alone, for `workflows` and
    `types`, keys its concurrency group by the run's head and runs its
    one job only for a run that a pull request event started."""
    triggers = _triggers(workflow)
    assert list(triggers) == ["workflow_run"]
    assert triggers["workflow_run"]["workflows"] == workflows
    assert triggers["workflow_run"]["types"] == types
    assert "github.event.workflow_run.head_sha" in workflow["concurrency"]["group"]
    assert workflow["concurrency"]["cancel-in-progress"] is False
    [job] = workflow["jobs"].values()
    events = json.dumps(list(gate_aggregate.PR_EVENTS), separators=(", ", ": "))
    assert job["if"] == (
        f"contains(fromJSON('{events}'), github.event.workflow_run.event)"
    ), "the job runs for the events whose runs the aggregate judges, no other"
    env = next(step["env"] for step in job["steps"] if "run" in step)
    assert env["HEAD_SHA"] == "${{ github.event.workflow_run.head_sha }}"


def _render_workflows(tmp_path: Path, base_answers: dict[str, str]) -> Path:
    return render_answers(tmp_path, base_answers, "react") / ".github" / "workflows"


def test_ci_ok_is_written_by_a_verdict_on_every_pr_run(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """The verdict wakes on any workflow run at a PR head, requested or
    completed, judges once with the aggregate and writes `ci-ok` on the
    head: it needs `statuses: write`. Its own runs and the other
    reacting workflows' runs do not wake it."""
    workflow = yaml.safe_load(
        (_render_workflows(tmp_path, base_answers) / "ci-verdict.yml").read_text()
    )
    assert workflow["name"] == "CI verdict"
    assert_reacts_to_pr_runs(
        workflow,
        ["**", "!CI verdict", "!Merge bot", "!Gate rerun"],
        ["requested", "completed"],
    )
    assert workflow["permissions"] == {
        "contents": "read",
        "actions": "read",
        "statuses": "write",
    }
    [job] = workflow["jobs"].values()
    assert job["steps"][-1]["run"] == "python3 scripts/ci/check_gate.py aggregate"


def test_the_ci_gate_carries_no_job_that_waits(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    """`ci-ok` is a status now. A job of that name in the gate would
    report a second `ci-ok` and wait for the other runs."""
    workflow = yaml.safe_load(
        (_render_workflows(tmp_path, base_answers) / "ci-ok.yml").read_text()
    )
    for name, job in workflow["jobs"].items():
        assert name != "ci-ok" and job.get("name") != "ci-ok"
        assert all("aggregate" not in str(step.get("run", "")) for step in job["steps"])


def test_the_merge_bot_fires_on_the_completion_of_a_pr_run(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    workflow = yaml.safe_load(
        (_render_workflows(tmp_path, base_answers) / "bot-merge.yml").read_text()
    )
    assert_reacts_to_pr_runs(
        workflow,
        ["**", "!CI verdict", "!Merge bot", "!Gate rerun"],
        ["completed"],
    )


def test_the_gate_rerun_fires_on_the_completion_of_a_gate_run(
    tmp_path: Path,
    base_answers: dict[str, str],
) -> None:
    workflow = yaml.safe_load(
        (_render_workflows(tmp_path, base_answers) / "gate-rerun.yml").read_text()
    )
    assert_reacts_to_pr_runs(workflow, ["CI gate"], ["completed"])
