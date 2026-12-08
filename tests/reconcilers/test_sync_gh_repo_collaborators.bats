#!/usr/bin/env bats
# Tests for scripts/sync-gh-repo-collaborators.sh. The
# script holds each direct collaborator at the managed role on every
# private repo whose BOT_MERGE_ENABLED variable is set. It skips org
# owners. The merge bot is then the one path to main. The tests use
# the same stubbed gh as the other reconcilers. The stub journals
# every mutation.

# The config stamp under test: tests/test_reconcilers.py renders one
# and runs this file against it.
REPO_ROOT="${RECONCILER_ROOT:?a rendered config stamp, set by tests/test_reconcilers.py}"
load org-file
# `run !` asserts a command fails; a bare `!` never fails a test.
bats_require_minimum_version 1.5.0

setup() {
    SANDBOX="$(mktemp -d)"
    export GH_STUB_STATE="$SANDBOX/state"
    export SYNC_COLLABORATORS_CONF="$SANDBOX/conf"
    PATH="$(dirname "$BATS_TEST_FILENAME")/stubs:$PATH"
    export PATH

    mkdir -p "$GH_STUB_STATE"/{repo_vars/vault,repo_vars/ledger,collaborators}
    : >"$GH_STUB_STATE/log"
    # webapp is public, vault and ledger private. The switch reaches vault only.
    printf 'webapp public 101\nvault private 102\nledger private 103\n' >"$GH_STUB_STATE/repos"
    export SYNC_ORG_FILE="$SANDBOX/org.yml"
    org_file webapp:public vault ledger
    printf 'true' >"$GH_STUB_STATE/repo_vars/vault/BOT_MERGE_ENABLED"
    printf 'owner-human\n' >"$GH_STUB_STATE/org_owners"

    cat >"$SYNC_COLLABORATORS_CONF" <<'EOF2'
ORG="acme"
SWITCH="BOT_MERGE_ENABLED"
MANAGED_ROLE="triage"
EOF2
}

teardown() { rm -rf "$SANDBOX"; }

sync() { run bash "$REPO_ROOT/scripts/sync-gh-repo-collaborators.sh" "$@"; }

@test "a non-owner with write on a switched private repo is set to the managed role" {
    printf 'owner-human admin\nagent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"FIXED   vault agent-bot: write, declared triage"* ]]
    grep -q 'api PUT repos/acme/vault/collaborators/agent-bot' "$GH_STUB_STATE/log"
    grep -q 'permission=triage' "$GH_STUB_STATE/log"
}

@test "an org owner is reported as the stated limit and never changed" {
    printf 'owner-human admin\n' >"$GH_STUB_STATE/collaborators/vault"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"NOTE    vault owner-human: org owner keeps admin"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "repos without the switch are out of scope, public or private" {
    printf 'agent-bot admin\n' >"$GH_STUB_STATE/collaborators/webapp"
    printf 'agent-bot admin\n' >"$GH_STUB_STATE/collaborators/ledger"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"OK      webapp: not switched"* ]]
    [[ "$output" == *"OK      ledger: not switched"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "dry-run reports drift, changes nothing, exits 1" {
    printf 'agent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"DRIFT   vault agent-bot: write, declared triage (would fix)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a converged repo reports OK per collaborator and exits 0" {
    printf 'agent-bot triage\n' >"$GH_STUB_STATE/collaborators/vault"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"OK      vault agent-bot = triage"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "SYNC_REPOS narrows a run: a switched repo outside it is not changed" {
    printf 'owner-human admin\nagent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    SYNC_REPOS=only:webapp sync
    [ "$status" -eq 0 ]
    [[ "$output" != *"vault"* ]]
    run ! grep -q 'repos/acme/vault' "$GH_STUB_STATE/log"
}

@test "an org with no private repo, declared or listed, converges with no private line" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    org_file webapp:public
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" != *"private"* ]]
    [[ "$output" == *"Converged"* ]]
}

@test "a token without the repo scope is UNREAD for the private repos, and the dry run exits 3" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'read:org' >"$GH_STUB_STATE/scopes"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope"*"gh auth refresh -s repo"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "a token with the repo scope that misses declared private repos is UNREAD for each" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    printf 'repo' >"$GH_STUB_STATE/scopes"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
    [[ "$output" == *"UNREAD  ledger (orgs/acme/repos): org.yml declares it private"* ]]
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

@test "a failed owner listing exits 2 and names the read, not drift" {
    printf 'owner-human admin\nagent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    : >"$GH_STUB_STATE/org_owners_unavailable"
    sync
    [ "$status" -eq 2 ]
    [[ "$output" == *"cannot read orgs/acme/members?role=admin (the org's owners)"* ]]
    [[ "$output" != *"Drift remains"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a variables read refused with 403 is UNREAD, not 'not switched'" {
    printf 'agent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    echo '403 repos/acme/vault/actions/variables' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault actions variables (repos/acme/vault/actions/variables): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" != *"vault: not switched"* ]]
    [[ "$output" != *"MANUAL"* ]]
    [[ "$output" != *"Converged"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a collaborator listing answered 404 is UNREAD with the forge's reason, and the dry run exits 3" {
    printf 'agent-bot write\n' >"$GH_STUB_STATE/collaborators/vault"
    echo '404 repos/acme/vault/collaborators*' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault collaborators (repos/acme/vault/collaborators?affiliation=direct): Not Found (HTTP 404)"* ]]
    [[ "$output" != *"MANUAL"* ]]
}
