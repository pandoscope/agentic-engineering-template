#!/usr/bin/env bats
# The contract marker that callers which narrow a run (pandoscope's
# `repo sync`) require before they pass SYNC_REPOS. Contract 2 adds the
# UNREAD line and exit 3 to the reconcilers' report, so a
# caller that reads UNREAD lines refuses scripts that print none.

# The config stamp under test: tests/test_reconcilers.py renders one
# and runs this file against it.
REPO_ROOT="${RECONCILER_ROOT:?a rendered config stamp, set by tests/test_reconcilers.py}"
load org-file

teardown() {
    if [[ -n "${SANDBOX:-}" ]]; then rm -rf "$SANDBOX"; fi
}

@test "scope.sh carries contract 2 as a top-level line" {
    grep -qx 'SYNC_REPOS_CONTRACT=2' "$REPO_ROOT/scripts/lib/scope.sh"
}

@test "report.sh prints an UNREAD line that raises no drift" {
    run bash -c '
        DRIFT=0 UNREAD=0
        . "$1/scripts/lib/report.sh"
        unread "vault rulesets (repos/acme/vault/rulesets): Not Found (HTTP 404)"
        echo "drift=$DRIFT unread=$UNREAD"
    ' _ "$REPO_ROOT"
    [ "$status" -eq 0 ]
    [ "${lines[0]}" == "UNREAD  vault rulesets (repos/acme/vault/rulesets): Not Found (HTTP 404)" ]
    [ "${lines[1]}" == "drift=0 unread=1" ]
}

@test "a seed with a MANUAL line beside an UNREAD line exits 1, not 3" {
    run bash -c '
        DRIFT=0 UNREAD=0
        . "$1/scripts/lib/report.sh"
        manual "app the-bot: not installed on the org at all"
        unread "vault rulesets (repos/acme/vault/rulesets): Not Found (HTTP 404)"
        seed_verdict
    ' _ "$REPO_ROOT"
    [ "$status" -eq 1 ]
    [ "${lines[2]}" == "Drift remains — see DRIFT/MANUAL lines above." ]
}

# --- whether the listing reached the private repositories
#
# lib/private-repos.sh against the stubbed gh: the org file declares
# webapp public and vault private, and gh's token names no scopes
# unless a test writes the stub's `scopes` file.

private_setup() {
    SANDBOX="$(mktemp -d)"
    export GH_STUB_STATE="$SANDBOX/state" SYNC_ORG_FILE="$SANDBOX/org.yml"
    PATH="$(dirname "$BATS_TEST_FILENAME")/stubs:$PATH"
    mkdir -p "$GH_STUB_STATE"
    : >"$GH_STUB_STATE/log"
    printf 'webapp public 101\nvault private 102\n' >"$GH_STUB_STATE/repos"
    org_file webapp:public vault
}

# Run the check on the stub's listing, in the run's SYNC_REPOS scope,
# and print the counters and the repos it reported.
private_check() {
    run bash -c '
        set -euo pipefail
        ORG=acme DRIFT=0 UNREAD=0
        . "$1/scripts/lib/report.sh"
        . "$1/scripts/lib/gh-read.sh"
        . "$1/scripts/lib/scope.sh"
        . "$1/scripts/lib/private-repos.sh"
        REPOS="$(cat "$GH_STUB_STATE/repos")"
        private_repos_check REPOS "${2:-$(sync_repos_scope)}"
        echo "drift=$DRIFT unread=$UNREAD reported=$(awk NF <<<"$PRIVATE_REPOS_UNREAD" | paste -sd, -)"
    ' _ "$REPO_ROOT" "$@"
}

@test "a token whose scopes lack repo is one UNREAD line with the refresh" {
    private_setup
    printf 'public_repo, read:org' >"$GH_STUB_STATE/scopes"
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    private_check
    [ "$status" -eq 0 ]
    [ "${#lines[@]}" -eq 2 ]
    [ "${lines[0]}" == "UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope (it holds: public_repo, read:org), so the listing shows none of them. Refresh it: gh auth refresh -s repo" ]
    [ "${lines[1]}" == "drift=0 unread=1 reported=vault" ]
}

@test "a token that names no scopes at all lacks repo too" {
    private_setup
    : >"$GH_STUB_STATE/scopes"
    private_check
    [[ "${lines[0]}" == "UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope (it holds: none)"* ]]
}

@test "a token with repo and a declared private repo the listing lacks: UNREAD for that repo" {
    private_setup
    printf 'read:org, repo, workflow' >"$GH_STUB_STATE/scopes"
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    private_check
    [ "$status" -eq 0 ]
    [ "${#lines[@]}" -eq 2 ]
    [ "${lines[0]}" == "UNREAD  vault (orgs/acme/repos): org.yml declares it private, and the org's repo listing lacks it. gh's token may not see it, or it is archived or not created yet" ]
    [ "${lines[1]}" == "drift=0 unread=1 reported=vault" ]
}

@test "scopes that cannot be read and a declared private repo the listing lacks: UNREAD for that repo" {
    private_setup
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    private_check
    [ "${#lines[@]}" -eq 2 ]
    [[ "${lines[0]}" == "UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
    [ "${lines[1]}" == "drift=0 unread=1 reported=vault" ]
}

@test "a refused read of the scopes goes on to the org file" {
    private_setup
    printf 'public_repo' >"$GH_STUB_STATE/scopes"
    echo '403 user' >"$GH_STUB_STATE/refuse"
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    private_check
    [ "$status" -eq 0 ]
    [ "${#lines[@]}" -eq 2 ]
    [[ "${lines[0]}" == "UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
}

@test "no private repo declared and none listed prints no line" {
    private_setup
    org_file webapp:public
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    private_check
    [ "$status" -eq 0 ]
    [ "$output" == "drift=0 unread=0 reported=" ]
}

@test "declared private repos the listing shows print no line" {
    private_setup
    printf 'read:org, repo' >"$GH_STUB_STATE/scopes"
    private_check
    [ "$output" == "drift=0 unread=0 reported=" ]
}

@test "a narrowed run judges only its repos" {
    private_setup
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    SYNC_REPOS=only:webapp private_check
    [ "$output" == "drift=0 unread=0 reported=" ]
    printf 'public_repo' >"$GH_STUB_STATE/scopes"
    SYNC_REPOS=only:webapp private_check
    [ "$output" == "drift=0 unread=0 reported=" ]
    SYNC_REPOS=only:vault private_check
    [[ "${lines[0]}" == "UNREAD  the private repositories (orgs/acme/repos)"* ]]
}

@test "a scope of all judges every repo whatever SYNC_REPOS says" {
    private_setup
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    SYNC_REPOS=only:webapp private_check all
    [[ "${lines[0]}" == "UNREAD  vault (orgs/acme/repos)"* ]]
}

@test "the org file is read as the pandoscope CLI writes it, and only for its own org" {
    private_setup
    cat >"$SYNC_ORG_FILE" <<'YAML'
org: acme # the org
repos:
- name: "quoted"
  purpose: 'private: false is in the purpose, not a key'
- name: plain
  private: true
- name: open
  private: False
direct: x
YAML
    : >"$GH_STUB_STATE/repos"
    private_check
    [[ "$output" == *"UNREAD  quoted (orgs/acme/repos)"* ]]
    [[ "$output" == *"UNREAD  plain (orgs/acme/repos)"* ]]
    [[ "$output" != *"open"* ]]
    sed -i.bak 's/^org: acme/org: other/' "$SYNC_ORG_FILE"
    private_check
    [ "$output" == "drift=0 unread=0 reported=" ]
}

@test "every reconciler that reads the org's repo listing runs the private check" {
    local script
    for script in actions-credentials repo-collaborators repo-rulesets repo-settings; do
        grep -q '^private_repos_check REPOS ' "$REPO_ROOT/scripts/sync-gh-$script.sh"
        if grep -q 'no private repositories' "$REPO_ROOT/scripts/sync-gh-$script.sh"; then
            echo "$script still guesses from the listing" >&2
            return 1
        fi
    done
}
