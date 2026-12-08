#!/usr/bin/env bats
# Tests for scripts/sync-gh-repo-settings.sh, against the same stubbed gh
# as the other two reconcilers — extended with the bare repository
# object. The stub journals every mutation with its fields, so each
# case asserts both the report and what was actually PATCHed.

# The config stamp under test: tests/test_reconcilers.py renders one
# and runs this file against it.
REPO_ROOT="${RECONCILER_ROOT:?a rendered config stamp, set by tests/test_reconcilers.py}"
load org-file
# `run !` asserts a command fails; a bare `!` never fails a test.
bats_require_minimum_version 1.5.0

setup() {
    SANDBOX="$(mktemp -d)"
    export GH_STUB_STATE="$SANDBOX/state"
    export SYNC_SETTINGS_CONF="$SANDBOX/conf"
    export SYNC_SETTINGS_STATE_DIR="$SANDBOX/seedstate"
    PATH="$(dirname "$BATS_TEST_FILENAME")/stubs:$PATH"
    export PATH

    mkdir -p "$GH_STUB_STATE/repo_settings"
    : >"$GH_STUB_STATE/log"
    printf 'webapp public 101\nvault private 102\n' >"$GH_STUB_STATE/repos"
    export SYNC_ORG_FILE="$SANDBOX/org.yml"
    org_file webapp:public vault

    cat >"$SYNC_SETTINGS_CONF" <<'EOF'
ORG="acme"
SETTINGS=(
    "delete_branch_on_merge|true|all"
    "allow_squash_merge|false|all"
    "has_wiki|false|except:vault"
)
EOF
}

teardown() {
    rm -rf "$SANDBOX"
}

sync() {
    run bash "$REPO_ROOT/scripts/sync-gh-repo-settings.sh" "$@"
}

# Install a repo's live settings object in the stub.
live_settings() {
    cat >"$GH_STUB_STATE/repo_settings/$1.json"
}

converged_repo() {
    live_settings "$1" <<'EOF'
{"delete_branch_on_merge": true, "allow_squash_merge": false,
 "has_wiki": false, "allow_merge_commit": true}
EOF
}

@test "a converged org reports OK everywhere and exits 0" {
    converged_repo webapp
    converged_repo vault
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"OK      webapp delete_branch_on_merge = true"* ]]
    [[ "$output" == *"Converged"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "dry-run reports the drift, exits 1, and touches nothing" {
    converged_repo webapp
    live_settings vault <<'EOF'
{"delete_branch_on_merge": false, "allow_squash_merge": false, "has_wiki": true}
EOF
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"DRIFT   vault delete_branch_on_merge: false, declared true (would fix)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "apply PATCHes exactly the drifted setting and reports FIXED" {
    converged_repo webapp
    live_settings vault <<'EOF'
{"delete_branch_on_merge": false, "allow_squash_merge": false, "has_wiki": true}
EOF
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"FIXED   vault delete_branch_on_merge: false, declared true"* ]]
    grep -q 'api PATCH repos/acme/vault -F delete_branch_on_merge=true' "$GH_STUB_STATE/log"
    # The converged repo was not touched, and the out-of-scope setting
    # (has_wiki excepts vault) was not converged there.
    run ! grep -q 'repos/acme/webapp' "$GH_STUB_STATE/log"
    run ! grep -q 'has_wiki' "$GH_STUB_STATE/log"
}

@test "a scope excepts a repo: its divergence there is not drift" {
    converged_repo webapp
    live_settings vault <<'EOF'
{"delete_branch_on_merge": true, "allow_squash_merge": false, "has_wiki": true}
EOF
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"vault has_wiki"* ]]
}

@test "a setting the plan does not expose is a NOTE, never a MANUAL" {
    converged_repo webapp
    live_settings vault <<'EOF'
{"delete_branch_on_merge": null, "allow_squash_merge": false, "has_wiki": true}
EOF
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" == *"NOTE    vault delete_branch_on_merge: not exposed on the current plan"* ]]
    [[ "$output" != *"MANUAL  vault"* ]]
}

@test "a read that fails without a reason is UNREAD and says gh gave none" {
    converged_repo webapp
    # No settings file for vault: the stub's GET exits 1 and says nothing.
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault repository settings (repos/acme/vault): gh api exited 1 and gave no reason"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "a settings read refused with 403 is UNREAD with the forge's reason, and the dry run exits 3" {
    converged_repo webapp
    converged_repo vault
    echo '403 repos/acme/vault' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault repository settings (repos/acme/vault): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" != *"MANUAL"* ]]
    [[ "$output" != *"Converged"* ]]
    [[ "$output" == *"Not verified"* ]]
}

@test "a settings read answered 404 is UNREAD in an apply run too, and nothing is written" {
    converged_repo webapp
    converged_repo vault
    echo '404 repos/acme/vault' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault repository settings (repos/acme/vault): Not Found (HTTP 404)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "drift beside a refused read still exits 1" {
    live_settings webapp <<'EOF'
{"delete_branch_on_merge": false, "allow_squash_merge": false, "has_wiki": false}
EOF
    echo '403 repos/acme/vault' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"DRIFT   webapp delete_branch_on_merge"* ]]
    [[ "$output" == *"UNREAD  vault repository settings"* ]]
}

@test "a refused read during --seed is UNREAD, writes no snapshot for it, and exits 3" {
    converged_repo webapp
    converged_repo vault
    echo '404 repos/acme/vault' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault repository settings (repos/acme/vault): Not Found (HTTP 404)"* ]]
    [ -f "$SYNC_SETTINGS_STATE_DIR/webapp.json" ]
    [ ! -e "$SYNC_SETTINGS_STATE_DIR/vault.json" ]
}

@test "seed snapshots every repo's live settings" {
    converged_repo webapp
    live_settings vault <<'EOF'
{"delete_branch_on_merge": false, "allow_squash_merge": true, "has_wiki": true}
EOF
    sync --seed
    [ "$status" -eq 0 ]
    [ -f "$SYNC_SETTINGS_STATE_DIR/webapp.json" ]
    [ -f "$SYNC_SETTINGS_STATE_DIR/vault.json" ]
    run jq -r .delete_branch_on_merge "$SYNC_SETTINGS_STATE_DIR/vault.json"
    [ "$output" == "false" ]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an org with no private repo, declared or listed, converges with no private line" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    org_file webapp:public
    converged_repo webapp
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"private"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "declared private repos the listing shows print no private line" {
    printf 'read:org, repo' >"$GH_STUB_STATE/scopes"
    converged_repo webapp
    converged_repo vault
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"UNREAD"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "a token without the repo scope is UNREAD for the private repos, and the dry run exits 3" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'read:org, workflow' >"$GH_STUB_STATE/scopes"
    converged_repo webapp
    sync --dry-run
    [ "$status" -eq 3 ]
    [ "$(grep -c '^UNREAD' <<<"$output")" -eq 1 ]
    [[ "$output" == *"UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope (it holds: read:org, workflow)"*"gh auth refresh -s repo"* ]]
    [[ "$output" == *"Not verified"* ]]
}

@test "a token with the repo scope that misses a declared private repo is UNREAD for that repo" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'read:org, repo' >"$GH_STUB_STATE/scopes"
    converged_repo webapp
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private, and the org's repo listing lacks it"* ]]
    [[ "$output" != *"repo scope"* ]]
}

@test "a token whose scopes cannot be read and misses a declared private repo is UNREAD for that repo" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    converged_repo webapp
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
}

@test "a refused read of the scopes goes on to the org file" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'read:org' >"$GH_STUB_STATE/scopes"
    echo '403 user' >"$GH_STUB_STATE/refuse"
    converged_repo webapp
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
    [[ "$output" != *"repo scope"* ]]
}

@test "a narrowed run that does not name a missing private repo prints no line for it" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    converged_repo webapp
    SYNC_REPOS=only:webapp sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"vault"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "a narrowed run that names a missing private repo prints it UNREAD, not MANUAL" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    SYNC_REPOS=only:vault sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "SYNC_REPOS narrows a run: a drifted repo outside it is not reported" {
    converged_repo webapp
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

@test "a seed with a MANUAL line beside a refused read exits 1, not 3" {
    echo '404 repos/acme/webapp' >"$GH_STUB_STATE/refuse"
    SYNC_REPOS=only:webapp,webap sync --seed
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  webap: named by SYNC_REPOS but not in the org's repo listing"* ]]
    [[ "$output" == *"UNREAD  webapp repository settings (repos/acme/webapp): Not Found (HTTP 404)"* ]]
}
