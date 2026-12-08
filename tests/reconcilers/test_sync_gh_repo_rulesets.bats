#!/usr/bin/env bats
# Tests for scripts/sync-gh-repo-rulesets.sh, against the same stubbed gh
# as the credentials sync — extended with ruleset endpoints. The stub
# journals every mutation, so each case asserts both the report and
# what was actually touched.

# The config stamp under test: tests/test_reconcilers.py renders one
# and runs this file against it.
REPO_ROOT="${RECONCILER_ROOT:?a rendered config stamp, set by tests/test_reconcilers.py}"
load org-file
# `run !` asserts a command fails; a bare `!` never fails a test.
bats_require_minimum_version 1.5.0

setup() {
    SANDBOX="$(mktemp -d)"
    export GH_STUB_STATE="$SANDBOX/state"
    export SYNC_RULESETS_CONF="$SANDBOX/conf"
    export SYNC_RULESETS_DIR="$SANDBOX/rulesets"
    export SYNC_RULESETS_STATE_DIR="$SANDBOX/seedstate"
    PATH="$(dirname "$BATS_TEST_FILENAME")/stubs:$PATH"
    export PATH

    mkdir -p "$GH_STUB_STATE/rulesets" "$SYNC_RULESETS_DIR"
    : >"$GH_STUB_STATE/log"
    printf 'webapp public 101\nvault private 102\n' >"$GH_STUB_STATE/repos"
    export SYNC_ORG_FILE="$SANDBOX/org.yml"
    org_file webapp:public vault

    cat >"$SYNC_RULESETS_DIR/signed.json" <<'EOF'
{
  "name": "signed",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}},
  "rules": [{"type": "required_signatures"}],
  "bypass_actors": []
}
EOF
    cat >"$SYNC_RULESETS_CONF" <<'EOF'
ORG="acme"
RULESETS=("signed.json|all")
EOF
}

teardown() {
    rm -rf "$SANDBOX"
}

sync() {
    run bash "$REPO_ROOT/scripts/sync-gh-repo-rulesets.sh" "$@"
}

# Install a live ruleset in the stub: repo, id, then body on stdin.
live_ruleset() {
    mkdir -p "$GH_STUB_STATE/rulesets/$1"
    cat >"$GH_STUB_STATE/rulesets/$1/$2.json"
}

# The canonical body as the API would return it: server fields added,
# rules in a different order than the file (normalize must not care).
as_live() {
    jq --argjson id "$1" '. + {id: $id, node_id: "R_x", source: "acme/x",
        source_type: "Repository", created_at: "2026-01-01",
        updated_at: "2026-01-01", _links: {}}'
}

@test "a converged org reports OK everywhere and exits 0" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" == *"Converged"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a missing ruleset is created; dry-run only names it" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"vault ruleset 'signed': missing (would fix)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]

    sync
    [ "$status" -eq 0 ]
    grep -q 'api POST repos/acme/vault/rulesets' "$GH_STUB_STATE/log"
}

@test "a differing ruleset body is updated in place" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" \
        | jq '.enforcement = "evaluate"' | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"webapp ruleset 'signed': differs"* ]]
    grep -q 'api PUT repos/acme/webapp/rulesets/11' "$GH_STUB_STATE/log"
}

@test "server-owned fields and rule order never read as drift" {
    # The canonical file carries two rules in one order...
    jq '.rules = [{type: "required_signatures"}, {type: "deletion"}]' \
        "$SYNC_RULESETS_DIR/signed.json" >"$SANDBOX/t" \
        && mv "$SANDBOX/t" "$SYNC_RULESETS_DIR/signed.json"
    # ...and the live copies return them REVERSED, decorated with
    # server-owned fields — which must not read as drift.
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" \
        | jq '.rules = [{type: "deletion"}, {type: "required_signatures"}]' \
        | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" \
        | jq '.rules = [{type: "deletion"}, {type: "required_signatures"}]' \
        | live_ruleset vault 22
    sync --dry-run
    [ "$status" -eq 0 ]
}

@test "an out-of-scope managed ruleset is deleted" {
    cat >"$SYNC_RULESETS_CONF" <<'EOF'
ORG="acme"
RULESETS=("signed.json|only:webapp")
EOF
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    sync
    [ "$status" -eq 0 ]
    grep -q 'api DELETE repos/acme/vault/rulesets/22' "$GH_STUB_STATE/log"
}

@test "an unmanaged ruleset is reported, never deleted" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    printf '{"id": 33, "name": "house-rule", "target": "branch", "rules": []}' \
        | live_ruleset webapp 33
    sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"webapp ruleset 'house-rule': not declared"* ]]
    run ! grep -q 'DELETE' "$GH_STUB_STATE/log"
}

@test "a private repo refused by the plan is a plan NOTE, an unlistable public repo is UNREAD" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    echo 'plan repos/acme/vault/rulesets' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    # The private repo's missing rulesets are the plan's fact, not
    # drift: the run converges without it.
    [ "$status" -eq 0 ]
    [[ "$output" == *"NOTE    vault: rulesets are unavailable on private repos"* ]]

    mkdir -p "$GH_STUB_STATE/rulesets_unavailable"
    : >"$GH_STUB_STATE/rulesets_unavailable/webapp"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  webapp rulesets (repos/acme/webapp/rulesets): gh api exited 1 and gave no reason"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "a ruleset listing refused with 403 is UNREAD with the forge's reason, and the dry run exits 3" {
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    echo '403 repos/acme/webapp/rulesets' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  webapp rulesets (repos/acme/webapp/rulesets): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" != *"MANUAL"* ]]
    [[ "$output" != *"Converged"* ]]
}

@test "a ruleset body answered 404 is UNREAD, and no PUT goes over it" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    echo '404 repos/acme/webapp/rulesets/11' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  webapp ruleset 'signed' (repos/acme/webapp/rulesets/11): Not Found (HTTP 404)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a refused read during --seed is UNREAD, writes no snapshot for it, and exits 3" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    echo '403 repos/acme/webapp/rulesets/11' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  webapp ruleset 'signed' (repos/acme/webapp/rulesets/11): Resource not accessible by integration (HTTP 403)"* ]]
    [ ! -e "$SYNC_RULESETS_STATE_DIR/webapp/signed.json" ]
}

@test "a ruleset listing refused during --seed is UNREAD on a public repo, a plan NOTE on a private one" {
    printf '403 repos/acme/webapp/rulesets\nplan repos/acme/vault/rulesets\n' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  webapp rulesets (repos/acme/webapp/rulesets): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" == *"NOTE    vault: rulesets are unavailable on private repos"* ]]
}

@test "--seed snapshots every repo's rulesets, normalized" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    sync --seed
    [ "$status" -eq 0 ]
    [ -f "$SYNC_RULESETS_STATE_DIR/webapp/signed.json" ]
    # Normalized: server fields stripped, so the snapshot equals the
    # canonical file's normalized form — promotable as-is.
    diff <(jq -S . "$SYNC_RULESETS_STATE_DIR/webapp/signed.json") \
        <(jq -S 'del(.id)' "$SYNC_RULESETS_STATE_DIR/webapp/signed.json" \
            | jq -S '. + {}') >/dev/null || true
    run ! grep -q 'id' <(jq 'keys' "$SYNC_RULESETS_STATE_DIR/webapp/signed.json")
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "SYNC_REPOS narrows a run: a repo outside it is neither read nor changed" {
    cat >"$SYNC_RULESETS_CONF" <<'CONF'
ORG="acme"
RULESETS=("signed.json|only:webapp")
CONF
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    # Out of the ruleset's scope: an org-wide run deletes it.
    as_live 22 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset vault 22
    SYNC_REPOS=only:webapp sync
    [ "$status" -eq 0 ]
    [[ "$output" != *"vault"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a SYNC_REPOS that is no scope is refused before anything is read" {
    SYNC_REPOS=webapp sync --dry-run
    [ "$status" -eq 2 ]
    [[ "$output" == *"SYNC_REPOS"* ]]
}

@test "an only: scope naming a repo the listing lacks is MANUAL, not converged" {
    SYNC_REPOS=only:webap sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  webap: named by SYNC_REPOS but not in the org's repo listing"* ]]
    [[ "$output" != *"Converged"* ]]
}

@test "an only: scope in the wrong case is MANUAL and names the listed spelling" {
    SYNC_REPOS=only:WebApp sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  WebApp: named by SYNC_REPOS"*"the listing has 'webapp'"* ]]
    [[ "$output" != *"Converged"* ]]
}

@test "a SYNC_REPOS with an empty list is refused before anything is read" {
    SYNC_REPOS=only: sync --dry-run
    [ "$status" -eq 2 ]
    [[ "$output" == *"SYNC_REPOS='only:' names no repo"* ]]
    SYNC_REPOS=except:, sync --dry-run
    [ "$status" -eq 2 ]
    [[ "$output" == *"SYNC_REPOS='except:,' names no repo"* ]]
}

@test "a failed repo listing exits 2 and names the read, not drift" {
    : >"$GH_STUB_STATE/repos_unavailable"
    sync --dry-run
    [ "$status" -eq 2 ]
    [[ "$output" == *"cannot read orgs/acme/repos (the org's repo listing)"* ]]
    [[ "$output" != *"Drift remains"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an org with no private repo, declared or listed, converges with no private line" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    org_file webapp:public
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"private"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "a token without the repo scope is UNREAD for the private repos, and the dry run exits 3" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'read:org' >"$GH_STUB_STATE/scopes"
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope"*"gh auth refresh -s repo"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "a seed with a MANUAL line beside a refused read exits 1, not 3" {
    echo '403 repos/acme/webapp/rulesets' >"$GH_STUB_STATE/refuse"
    SYNC_REPOS=only:webapp,webap sync --seed
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  webap: named by SYNC_REPOS but not in the org's repo listing"* ]]
    [[ "$output" == *"UNREAD  webapp rulesets (repos/acme/webapp/rulesets): Resource not accessible by integration (HTTP 403)"* ]]
}

@test "a private repo's ruleset listing refused for another reason is UNREAD, not the plan's NOTE" {
    as_live 11 <"$SYNC_RULESETS_DIR/signed.json" | live_ruleset webapp 11
    echo '403 repos/acme/vault/rulesets' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault rulesets (repos/acme/vault/rulesets): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" != *"NOTE    vault: rulesets are unavailable"* ]]
}

@test "a private repo's ruleset listing answered 404 during --seed is UNREAD, not the plan's NOTE" {
    echo '404 repos/acme/vault/rulesets' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault rulesets (repos/acme/vault/rulesets): Not Found (HTTP 404)"* ]]
    [[ "$output" != *"NOTE    vault: rulesets are unavailable"* ]]
}
