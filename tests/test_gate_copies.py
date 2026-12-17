"""The gate's multi-copy files stay pinned template-first, and the drift
check that keeps every stamped repo honest reaches its verdict.
"""

from tests.gate_support import GATE_DIR, KEYWORDS, ROOT

GATE_COPY_ROOTS = (
    ROOT / "scripts" / "ci",
    ROOT / "decision-memory" / "scripts" / "ci",
    ROOT / "evidence-memory" / "scripts" / "ci",
)


def test_gate_script_copies_are_byte_identical_template_first():
    """Every module the gate is split into, not just the entry: a copy
    that kept an old `gate_leaks.py` would run old rules under a current
    `check_gate.py` and nothing else would say so."""
    sources = sorted(GATE_DIR.glob("*.py"))
    assert [path.name for path in sources] == [
        "check_gate.py",
        "gate_aggregate.py",
        "gate_api.py",
        "gate_approval.py",
        "gate_leaks.py",
        "gate_merge.py",
        "gate_payload.py",
        "gate_rerun.py",
        "gate_reviews.py",
        "gate_ticket.py",
    ]
    for source in sources:
        for copy_root in GATE_COPY_ROOTS:
            copy = copy_root / source.name
            assert copy.exists(), f"{copy} is missing"
            assert copy.read_bytes() == source.read_bytes(), (
                f"{copy} drifted from the template copy"
            )


def test_no_copy_carries_a_module_the_template_dropped():
    """The pin cuts both ways: a module deleted from the template but
    left behind in a copy would still be imported there."""
    expected = {path.name for path in GATE_DIR.glob("*.py")}
    for copy_root in GATE_COPY_ROOTS:
        assert {path.name for path in copy_root.glob("*.py")} == expected


def test_store_keyword_files_are_byte_identical_to_the_template():
    source = (
        ROOT
        / "template"
        / "{% if agentic_forge == 'github' %}.github{% endif %}"
        / "reference-keywords.json"
    ).read_bytes()
    for copy in (
        ROOT / ".github" / "reference-keywords.json",
        ROOT / "decision-memory" / ".github" / "reference-keywords.json",
        ROOT / "evidence-memory" / ".github" / "reference-keywords.json",
    ):
        assert copy.read_bytes() == source, f"{copy} drifted from the template copy"


def test_merge_approvers_template_is_pinned_across_stores():
    """#252: the stores carry the approvers file too. Each store copy
    matches the template source byte for byte. One PR therefore changes
    the allowlist for every subtemplate."""
    github = "{% if agentic_forge == 'github' %}.github{% endif %}"
    source = (ROOT / "template" / github / "merge-approvers.json.jinja").read_bytes()
    for store in ("decision-memory", "evidence-memory"):
        copy = ROOT / store / ".github" / "merge-approvers.json.jinja"
        assert copy.exists(), f"{copy} is missing"
        assert copy.read_bytes() == source, f"{copy} drifted from the template copy"


def test_store_merge_bots_are_byte_identical_to_the_template():
    """#386: a fix to the merge bot reaches every store in the same PR.
    Each store copy matches the template source byte for byte."""
    github = "{% if agentic_forge == 'github' %}.github{% endif %}"
    source = (
        ROOT / "template" / github / "workflows" / "bot-merge.yml.jinja"
    ).read_bytes()
    for store in ("decision-memory", "evidence-memory"):
        copy = ROOT / store / ".github" / "workflows" / "bot-merge.yml.jinja"
        assert copy.exists(), f"{copy} is missing"
        assert copy.read_bytes() == source, f"{copy} drifted from the template copy"


def test_store_verdicts_are_byte_identical_to_the_template():
    """#406: `ci-ok` is the verdict's status on the head, in every store
    as in the template. Each store copy matches the template source byte
    for byte, so one PR changes the verdict everywhere."""
    github = "{% if agentic_forge == 'github' %}.github{% endif %}"
    source = (
        ROOT / "template" / github / "workflows" / "ci-verdict.yml.jinja"
    ).read_bytes()
    for store in ("decision-memory", "evidence-memory"):
        copy = ROOT / store / ".github" / "workflows" / "ci-verdict.yml.jinja"
        assert copy.exists(), f"{copy} is missing"
        assert copy.read_bytes() == source, f"{copy} drifted from the template copy"


MERGE_BOT_PERMISSIONS = [
    "permission-actions: read",
    "permission-contents: write",
    "permission-issues: write",
    "permission-pull-requests: write",
]


def mint_step(text):
    """The lines of the step that mints the release-bot token in `text`,
    from its `- name:` up to the next step."""
    lines = text.splitlines()
    start = lines.index("      - name: Mint release-bot installation token")
    end = start + 1
    while end < len(lines) and not lines[end].startswith("      - "):
        end += 1
    return [line.strip() for line in lines[start:end]]


def test_every_merge_bot_mints_its_token_with_exactly_its_permissions():
    """Points 6 and 7 of #386: the release-bot token asks for exactly
    the permissions the merge job needs, so a missing one fails the
    minting and GitHub names it. It is minted for the current repository
    only: no `owner` and no `repositories` input widens it."""
    github = "{% if agentic_forge == 'github' %}.github{% endif %}"
    files = [
        ROOT / ".github" / "workflows" / "bot-merge.yml",
        ROOT / "template" / github / "workflows" / "bot-merge.yml.jinja",
        ROOT / "decision-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
        ROOT / "evidence-memory" / ".github" / "workflows" / "bot-merge.yml.jinja",
    ]
    for path in files:
        step = mint_step(path.read_text())
        permissions = sorted(line for line in step if line.startswith("permission-"))
        assert permissions == MERGE_BOT_PERMISSIONS, path
        inputs = [line.split(":")[0] for line in step]
        assert "owner" not in inputs, path
        assert "repositories" not in inputs, path


def test_store_gate_workflows_carry_the_approval_job():
    """#252: a store's ci-ok once went green with no approval job under
    any condition, so its green meant less than a template repo's. Each
    store now carries the template's job block verbatim, behind the same
    answer."""
    github = "{% if agentic_forge == 'github' %}.github{% endif %}"
    template = (
        ROOT / "template" / github / "workflows" / "ci-ok.yml.jinja"
    ).read_text()
    block = template[
        template.index("{% if agentic_merge_approval_gate %}  approval:") :
    ]
    block = block[: block.index("{% endif %}  ci-ok:") + len("{% endif %}  ci-ok:")]
    for store in ("decision-memory", "evidence-memory"):
        text = (ROOT / store / ".github" / "workflows" / "ci-ok.yml.jinja").read_text()
        assert block in text, f"{store}: approval job block differs from the template's"


def test_store_gate_workflows_are_identical_and_unticketed():
    dm = (
        ROOT / "decision-memory" / ".github" / "workflows" / "ci-ok.yml.jinja"
    ).read_text()
    em = (
        ROOT / "evidence-memory" / ".github" / "workflows" / "ci-ok.yml.jinja"
    ).read_text()
    assert dm == em
    assert "ticket" not in dm.split("jobs:")[1].split("review-answers")[0]
    template = (
        ROOT
        / "template"
        / "{% if agentic_forge == 'github' %}.github{% endif %}"
        / "workflows"
        / "ci-ok.yml.jinja"
    ).read_text()
    assert "check_gate.py ticket" in template
    # The comments carry the central file's ACTUAL values, injected at
    # render time — the rendered root copy shows the marker itself and
    # no jinja residue, so readers never chase an indirection.
    assert "reference_keywords()" in template
    root_copy = (ROOT / ".github" / "workflows" / "ci-ok.yml").read_text()
    assert KEYWORDS["no_commit_marker"] in root_copy
    assert "{%" not in root_copy and "reference_keywords" not in root_copy


def test_drift_check_fails_loudly_on_claude_md_drift():
    """Measured on pandoscope/disambiguate#82: `copier recopy` asks
    "Overwrite CLAUDE.md? (Y/n)" wherever that file diverged, and a
    non-interactive runner dies there before the diff — the drift
    check never reached its verdict. --overwrite gets past the prompt;
    the verdict then covers CLAUDE.md like every other stamped file.
    Ruled on #213: CLAUDE.md must not drift in any repo, so no restore
    exempts it (#199)."""
    text = (
        ROOT
        / "template"
        / "{% if agentic_forge == 'github' %}.github{% endif %}"
        / "workflows"
        / "lint.yml.jinja"
    ).read_text()
    recopy = text[text.index("copier recopy") : text.index("git status --porcelain")]
    assert "--overwrite" in recopy
    assert "git checkout -- CLAUDE.md" not in text


def test_drift_check_blanks_installer_owned_lock_hashes():
    """Measured on pandoscope/disambiguate#82 (#214): the post-render
    skill installer recomputes every computedHash in skills-lock.json,
    so the stamped hashes are stale by construction in every consumer.
    The verdict compares the lock with those fields blanked — skill
    set, sources and paths still fail loudly; the one installer-owned
    field does not."""
    text = (
        ROOT
        / "template"
        / "{% if agentic_forge == 'github' %}.github{% endif %}"
        / "workflows"
        / "lint.yml.jinja"
    ).read_text()
    step = text[text.index("copier recopy") : text.index("git status --porcelain")]
    assert "computedHash" in step
    assert "skills-lock.json" in step
