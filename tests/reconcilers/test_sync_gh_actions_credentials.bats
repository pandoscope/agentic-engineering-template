#!/usr/bin/env bats
# Tests for scripts/sync-gh-actions-credentials.sh, against a stubbed gh.
#
# The stub serves a filesystem picture of the org (variables, secrets,
# repos, app installation) and journals every mutation, so each test
# asserts BOTH halves of the contract: what the report says, and what
# the script actually touched. Secret VALUES never appear anywhere —
# the stub records only names, like the real API would.

# The config stamp under test: tests/test_reconcilers.py renders one
# and runs this file against it.
REPO_ROOT="${RECONCILER_ROOT:?a rendered config stamp, set by tests/test_reconcilers.py}"
load org-file
# `run !` asserts a command fails; a bare `!` never fails a test.
bats_require_minimum_version 1.5.0

setup() {
    SANDBOX="$(mktemp -d)"
    export GH_STUB_STATE="$SANDBOX/state"
    export SYNC_CREDENTIALS_SECRETS_DIR="$SANDBOX/.secrets"
    export SYNC_CREDENTIALS_CONF="$SANDBOX/conf"
    PATH="$(dirname "$BATS_TEST_FILENAME")/stubs:$PATH"
    export PATH

    mkdir -p "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets} \
        "$SYNC_CREDENTIALS_SECRETS_DIR"
    : >"$GH_STUB_STATE/log"

    # A two-repo org: one public (org credentials reach it), one private
    # (needs its own copies).
    printf 'webapp public 101\nvault private 102\n' >"$GH_STUB_STATE/repos"
    export SYNC_ORG_FILE="$SANDBOX/org.yml"
    org_file webapp:public vault
    printf '{"id": 77, "app_slug": "the-bot", "repository_selection": "all"}\n' \
        >"$GH_STUB_STATE/installation.json"

    cat >"$SYNC_CREDENTIALS_CONF" <<'EOF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=(
    "var|BOT_ID|all|id-123"
    "var|STORE|all|acme/store"
    "secret|BOT_KEY|all|BOT_KEY.pem"
)
EOF
    echo "key material" >"$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem"

    # Converged baseline; tests knock individual pieces out of it.
    printf 'id-123' >"$GH_STUB_STATE/org_vars/BOT_ID"
    printf 'acme/store' >"$GH_STUB_STATE/org_vars/STORE"
    : >"$GH_STUB_STATE/org_secrets/BOT_KEY"
    mkdir -p "$GH_STUB_STATE/repo_vars/vault" "$GH_STUB_STATE/repo_secrets/vault"
    printf 'id-123' >"$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    printf 'acme/store' >"$GH_STUB_STATE/repo_vars/vault/STORE"
    : >"$GH_STUB_STATE/repo_secrets/vault/BOT_KEY"
}

teardown() {
    rm -rf "$SANDBOX"
}

sync() {
    run bash "$REPO_ROOT/scripts/sync-gh-actions-credentials.sh" "$@"
}

@test "a converged org reports OK everywhere and exits 0" {
    sync --dry-run
    [ "$status" -eq 0 ]
    [[ "$output" == *"Converged"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "dry-run names drift but touches nothing" {
    rm "$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"vault var BOT_ID: missing"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "normal mode sets a private repo's missing var and secret" {
    rm "$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    rm "$GH_STUB_STATE/repo_secrets/vault/BOT_KEY"
    sync
    [ "$status" -eq 0 ]
    grep -q 'variable set BOT_ID --repo acme/vault' "$GH_STUB_STATE/log"
    grep -q 'secret set BOT_KEY --repo acme/vault' "$GH_STUB_STATE/log"
}

@test "a wrong-valued variable is detectable and gets fixed without --force" {
    printf 'id-OLD' >"$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"vault var BOT_ID: repo has 'id-OLD', config wants 'id-123'"* ]]
    grep -q 'variable set BOT_ID --repo acme/vault' "$GH_STUB_STATE/log"
}

@test "a repo-level variable shadowing the org value on a public repo is deleted" {
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp"
    printf 'stale-id' >"$GH_STUB_STATE/repo_vars/webapp/BOT_ID"
    sync
    [ "$status" -eq 0 ]
    grep -q 'variable delete BOT_ID --repo acme/webapp' "$GH_STUB_STATE/log"
}

@test "a shadowing secret is only reported without --force, deleted with it" {
    mkdir -p "$GH_STUB_STATE/repo_secrets/webapp"
    : >"$GH_STUB_STATE/repo_secrets/webapp/BOT_KEY"
    sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"webapp secret BOT_KEY"*"--force"* ]]
    run ! grep -q 'secret delete' "$GH_STUB_STATE/log"

    sync --force
    [ "$status" -eq 0 ]
    grep -q 'secret delete BOT_KEY --repo acme/webapp' "$GH_STUB_STATE/log"
}

@test "an existing secret is rewritten only under --force" {
    sync
    [ "$status" -eq 0 ]
    run ! grep -q 'secret set' "$GH_STUB_STATE/log"

    sync --force
    [ "$status" -eq 0 ]
    grep -q 'secret set BOT_KEY --org acme' "$GH_STUB_STATE/log"
    grep -q 'secret set BOT_KEY --repo acme/vault' "$GH_STUB_STATE/log"
}

@test "a missing secret with no file in .secrets/ is MANUAL, not a crash" {
    rm "$GH_STUB_STATE/repo_secrets/vault/BOT_KEY"
    rm "$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem"
    sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  vault secret BOT_KEY"* ]]
}

@test "an adopt-mode variable takes the org value and mirrors it to private repos" {
    cat >"$SYNC_CREDENTIALS_CONF" <<'EOF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|BOARD|all|@adopt")
EOF
    # The trimmed config manages nothing else, so the baseline fixtures
    # would all read as unmanaged drift — clear them.
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    mkdir -p "$GH_STUB_STATE/org_vars"
    printf 'https://board' >"$GH_STUB_STATE/org_vars/BOARD"
    sync
    [ "$status" -eq 0 ]
    grep -q 'variable set BOARD --repo acme/vault' "$GH_STUB_STATE/log"
}

@test "--seed lays out empty placeholders that the sync refuses to upload" {
    rm "$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem"
    rm "$GH_STUB_STATE/org_secrets/BOT_KEY"
    sync --seed
    [ "$status" -eq 0 ]
    [ -f "$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem" ]
    [ ! -s "$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem" ]

    # The placeholder is empty, so the missing org secret must be MANUAL
    # — uploading an empty file would replace a credential with nothing.
    sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  org secret BOT_KEY"* ]]
    run ! grep -q 'secret set' "$GH_STUB_STATE/log"
}

@test "shadows on public repos survive while the org level cannot converge" {
    # The org secret is missing and there is no material to set it from,
    # so the org CANNOT converge this run — the public repo's shadow may
    # be the only working copy and must survive, whatever the mode. The
    # fixable org var still gets fixed in the same pass.
    printf 'id-OLD' >"$GH_STUB_STATE/org_vars/BOT_ID"
    rm "$GH_STUB_STATE/org_secrets/BOT_KEY"
    rm "$SYNC_CREDENTIALS_SECRETS_DIR/BOT_KEY.pem"
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp" "$GH_STUB_STATE/repo_secrets/webapp"
    printf 'id-123' >"$GH_STUB_STATE/repo_vars/webapp/BOT_ID"
    : >"$GH_STUB_STATE/repo_secrets/webapp/BOT_KEY"
    sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"org has 'id-OLD', config wants 'id-123'"* ]]
    [[ "$output" == *"webapp var BOT_ID"*"deferred"* ]]
    [[ "$output" == *"webapp secret BOT_KEY"*"deferred"* ]]
    grep -q 'variable set BOT_ID --org acme' "$GH_STUB_STATE/log"
    run ! grep -q 'variable delete' "$GH_STUB_STATE/log"
    run ! grep -q 'secret delete' "$GH_STUB_STATE/log"
}

@test "once the org converges in the same run, shadow deletion proceeds" {
    # The counterpart: org drift that IS fixed this run leaves the org
    # good, so deleting the public repo's shadow in the same pass is safe.
    printf 'id-OLD' >"$GH_STUB_STATE/org_vars/BOT_ID"
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp"
    printf 'id-123' >"$GH_STUB_STATE/repo_vars/webapp/BOT_ID"
    sync
    [ "$status" -eq 0 ]
    grep -q 'variable set BOT_ID --org acme' "$GH_STUB_STATE/log"
    grep -q 'variable delete BOT_ID --repo acme/webapp' "$GH_STUB_STATE/log"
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
    printf 'read:org, workflow' >"$GH_STUB_STATE/scopes"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the private repositories (orgs/acme/repos): gh's token lacks the repo scope (it holds: read:org, workflow)"*"gh auth refresh -s repo"* ]]
    [[ "$output" != *"MANUAL"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a variable nobody declared is drift wherever it lives" {
    printf 'oops' >"$GH_STUB_STATE/org_vars/STRAY_ORG"
    mkdir -p "$GH_STUB_STATE/repo_vars/vault" "$GH_STUB_STATE/repo_secrets/vault"
    printf 'oops' >"$GH_STUB_STATE/repo_vars/vault/STRAY_REPO"
    : >"$GH_STUB_STATE/repo_secrets/vault/STRAY_SECRET"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"org var STRAY_ORG: not declared"*"'oops'"* ]]
    [[ "$output" == *"vault var STRAY_REPO: not declared"* ]]
    [[ "$output" == *"vault secret STRAY_SECRET: not declared"* ]]
    # Reported, never auto-deleted: destruction stays a human's call.
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an only-scoped secret is expected on its repos and drift elsewhere" {
    cat >"$SYNC_CREDENTIALS_CONF" <<'EOF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=(
    "var|BOT_ID|all|id-123"
    "var|STORE|all|acme/store"
    "secret|BOT_KEY|all|BOT_KEY.pem"
    "secret|COV_TOKEN|only:webapp|COV_TOKEN"
)
EOF
    mkdir -p "$GH_STUB_STATE/repo_secrets/webapp"
    : >"$GH_STUB_STATE/repo_secrets/webapp/COV_TOKEN"
    sync --dry-run
    # Present on its declared repo: fine, even without local material.
    [ "$status" -eq 0 ]
    [[ "$output" == *"OK      webapp secret COV_TOKEN exists"* ]]

    # The same secret on a repo outside its scope is drift.
    mkdir -p "$GH_STUB_STATE/repo_secrets/vault"
    : >"$GH_STUB_STATE/repo_secrets/vault/COV_TOKEN"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"vault secret COV_TOKEN: outside the credential's scope 'only:webapp'"* ]]
}

@test "an except-scoped variable selects every public repo minus the excluded" {
    printf 'webapp public 101\nsite public 103\nvault private 102\n' \
        >"$GH_STUB_STATE/repos"
    cat >"$SYNC_CREDENTIALS_CONF" <<'EOF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|FLAG|except:webapp|on")
EOF
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    mkdir -p "$GH_STUB_STATE/org_vars" "$GH_STUB_STATE/org_var_meta" \
        "$GH_STUB_STATE/org_var_repos"
    printf 'on' >"$GH_STUB_STATE/org_vars/FLAG"
    printf 'selected' >"$GH_STUB_STATE/org_var_meta/FLAG"
    # Selection wrongly contains the excluded repo instead of site.
    printf 'webapp\n' >"$GH_STUB_STATE/org_var_repos/FLAG"
    sync
    [ "$status" -eq 0 ]
    grep -q -- '--visibility selected --repos site' "$GH_STUB_STATE/log"
    # The private repo (not excluded) got its mirrored copy.
    grep -q 'variable set FLAG --repo acme/vault --body on' "$GH_STUB_STATE/log"

    # The excluded repo carrying a copy anyway is deleted as
    # out-of-scope once the org level is converged.
    : >"$GH_STUB_STATE/log"
    printf 'site\n' >"$GH_STUB_STATE/org_var_repos/FLAG"
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp" "$GH_STUB_STATE/repo_vars/vault"
    printf 'on' >"$GH_STUB_STATE/repo_vars/vault/FLAG"
    printf 'on' >"$GH_STUB_STATE/repo_vars/webapp/FLAG"
    sync
    [ "$status" -eq 0 ]
    [[ "$output" == *"webapp var FLAG: outside the credential's scope 'except:webapp'"* ]]
    grep -q 'variable delete FLAG --repo acme/webapp' "$GH_STUB_STATE/log"
}

@test "--seed snapshots the readable online state" {
    printf 'extra' >"$GH_STUB_STATE/org_vars/EXTRA"
    sync --seed
    [ "$status" -eq 0 ]
    grep -q '^BOT_ID=id-123$' "$SYNC_CREDENTIALS_SECRETS_DIR/state/org-vars.env"
    grep -q '^EXTRA=extra$' "$SYNC_CREDENTIALS_SECRETS_DIR/state/org-vars.env"
    grep -q '^BOT_KEY' "$SYNC_CREDENTIALS_SECRETS_DIR/state/org-secrets.txt"
    grep -q '^BOT_ID=id-123$' "$SYNC_CREDENTIALS_SECRETS_DIR/state/repos/vault.vars.env"
    grep -qx 'BOT_KEY' "$SYNC_CREDENTIALS_SECRETS_DIR/state/repos/vault.secrets.txt"
    [ -f "$SYNC_CREDENTIALS_SECRETS_DIR/state/apps.txt" ]
    # Snapshotting never writes anything back.
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an unreadable installation repo list is UNREAD, not installed-nowhere" {
    printf '{"id": 77, "app_slug": "the-bot", "repository_selection": "selected"}\n' \
        >"$GH_STUB_STATE/installation.json"
    rm -f "$GH_STUB_STATE/installation_repos"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  app the-bot's repositories (user/installations/77/repositories): gh api exited 1 and gave no reason"* ]]
    [[ "$output" != *"not installed on"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "an installation repo list refused with 403 is UNREAD with the forge's reason" {
    printf '{"id": 77, "app_slug": "the-bot", "repository_selection": "selected"}\n' \
        >"$GH_STUB_STATE/installation.json"
    printf 'webapp\nvault\n' >"$GH_STUB_STATE/installation_repos"
    echo '403 user/installations/77/repositories' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  app the-bot's repositories (user/installations/77/repositories): Resource not accessible by integration (HTTP 403)"* ]]
    [[ "$output" != *"MANUAL"* ]]
    [[ "$output" != *"Converged"* ]]
    [[ "$output" == *"Not verified"* ]]
}

@test "an installation listing answered 404 is UNREAD, not 'not installed on the org at all'" {
    echo '404 orgs/acme/installations' >"$GH_STUB_STATE/refuse"
    sync --dry-run
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the org's app installations (orgs/acme/installations): Not Found (HTTP 404)"* ]]
    [[ "$output" != *"not installed on the org at all"* ]]
    [[ "$output" != *"MANUAL"* ]]
}

@test "an app the installation listing lacks is still MANUAL" {
    rm "$GH_STUB_STATE/installation.json"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  app the-bot: not installed on the org at all"* ]]
}

@test "org variables answered 404 are UNREAD, and nothing is set over them" {
    echo '404 orgs/acme/actions/variables' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the org's variables (orgs/acme/actions/variables): Not Found (HTTP 404)"* ]]
    [[ "$output" != *"org var BOT_ID: missing"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "org secrets refused with 403 are UNREAD, and nothing is set over them" {
    echo '403 orgs/acme/actions/secrets' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the org's secrets (orgs/acme/actions/secrets): Resource not accessible by integration (HTTP 403)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a repo's variables answered 404 are UNREAD, and nothing is set over them" {
    echo '404 repos/acme/vault/actions/variables' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault variables (repos/acme/vault/actions/variables): Not Found (HTTP 404)"* ]]
    [[ "$output" != *"vault var BOT_ID: missing"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a repo's secrets refused with 403 are UNREAD, and nothing is set over them" {
    echo '403 repos/acme/vault/actions/secrets' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault secrets (repos/acme/vault/actions/secrets): Resource not accessible by integration (HTTP 403)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a refused selection of an except-scoped variable is UNREAD, and nothing is set over it" {
    printf 'webapp public 101\nsite public 103\nvault private 102\n' \
        >"$GH_STUB_STATE/repos"
    cat >"$SYNC_CREDENTIALS_CONF" <<'EOF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|FLAG|except:webapp|on")
EOF
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    mkdir -p "$GH_STUB_STATE/org_vars" "$GH_STUB_STATE/org_var_meta" \
        "$GH_STUB_STATE/org_var_repos" "$GH_STUB_STATE/repo_vars/vault"
    printf 'on' >"$GH_STUB_STATE/org_vars/FLAG"
    printf 'selected' >"$GH_STUB_STATE/org_var_meta/FLAG"
    printf 'site\n' >"$GH_STUB_STATE/org_var_repos/FLAG"
    printf 'on' >"$GH_STUB_STATE/repo_vars/vault/FLAG"
    echo '403 orgs/acme/actions/variables/FLAG/repositories' >"$GH_STUB_STATE/refuse"
    sync
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  org var FLAG's selected repositories (orgs/acme/actions/variables/FLAG/repositories): Resource not accessible by integration (HTTP 403)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "shadows on public repos survive while an org-level read is refused" {
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp"
    printf 'stale-id' >"$GH_STUB_STATE/repo_vars/webapp/BOT_ID"
    echo '403 orgs/acme/actions/secrets' >"$GH_STUB_STATE/refuse"
    sync
    [[ "$output" == *"UNREAD  the org's secrets"* ]]
    run ! grep -q 'variable delete' "$GH_STUB_STATE/log"
}

@test "a refused read during --seed is UNREAD, writes no snapshot for it, and exits 3" {
    echo '403 orgs/acme/actions/variables' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  the org's variables (orgs/acme/actions/variables): Resource not accessible by integration (HTTP 403)"* ]]
    [ ! -e "$SYNC_CREDENTIALS_SECRETS_DIR/state/org-vars.env" ]
    grep -q '^BOT_KEY' "$SYNC_CREDENTIALS_SECRETS_DIR/state/org-secrets.txt"
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an uncovered repo is added to the app installation, not just reported" {
    printf '{"id": 77, "app_slug": "the-bot", "repository_selection": "selected"}\n' \
        >"$GH_STUB_STATE/installation.json"
    printf 'webapp\n' >"$GH_STUB_STATE/installation_repos"
    sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"app the-bot: not installed on vault (would fix)"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]

    sync
    [ "$status" -eq 0 ]
    grep -q 'api PUT user/installations/77/repositories/102' "$GH_STUB_STATE/log"
}

@test "SYNC_REPOS narrows a run: org-level state and repos outside it are left alone" {
    rm "$GH_STUB_STATE/org_vars/BOT_ID" "$GH_STUB_STATE/repo_vars/vault/STORE"
    SYNC_REPOS=only:webapp sync
    [ "$status" -eq 0 ]
    [[ "$output" != *"vault"* ]]
    [[ "$output" != *"BOT_ID"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a SYNC_REPOS that is no scope is refused before anything is read" {
    SYNC_REPOS=webapp sync --dry-run
    [ "$status" -eq 2 ]
    [[ "$output" == *"SYNC_REPOS"* ]]
}

@test "a narrowed run places the admitted repo's declared variables" {
    cat >"$SYNC_CREDENTIALS_CONF" <<'CONF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=(
    "var|BOT_ID|all|id-123"
    "var|STORE|all|acme/store"
    "var|VAULT_URL|only:vault|https://vault"
    "secret|BOT_KEY|all|BOT_KEY.pem"
)
CONF
    rm "$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    SYNC_REPOS=only:vault sync
    [ "$status" -eq 0 ]
    grep -q 'variable set BOT_ID --repo acme/vault --body id-123' "$GH_STUB_STATE/log"
    grep -q 'variable set VAULT_URL --repo acme/vault --body https://vault' "$GH_STUB_STATE/log"
    # The org level is read, never written, and never reported on.
    [[ "$output" != *"org var"* ]]
    run ! grep -q -- '--org' "$GH_STUB_STATE/log"
}

@test "a narrowed run resolves an @adopt value from the org without writing the org" {
    cat >"$SYNC_CREDENTIALS_CONF" <<'CONF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|BOARD|all|@adopt")
CONF
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    mkdir -p "$GH_STUB_STATE/org_vars"
    printf 'https://board' >"$GH_STUB_STATE/org_vars/BOARD"
    SYNC_REPOS=only:vault sync
    [ "$status" -eq 0 ]
    grep -q 'variable set BOARD --repo acme/vault --body https://board' "$GH_STUB_STATE/log"
    run ! grep -q -- '--org' "$GH_STUB_STATE/log"
}

@test "a narrowed run reports an @adopt with no value anywhere as MANUAL" {
    cat >"$SYNC_CREDENTIALS_CONF" <<'CONF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|BOARD|all|@adopt")
CONF
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    SYNC_REPOS=only:vault sync
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  var BOARD: value is @adopt"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a narrowed run reports a shadowing copy as drift and deletes nothing" {
    # A narrowed run makes no claim about the org level, so a public
    # repo's shadow may be the only working copy: reported, kept.
    mkdir -p "$GH_STUB_STATE/repo_vars/webapp" "$GH_STUB_STATE/repo_secrets/webapp"
    printf 'id-123' >"$GH_STUB_STATE/repo_vars/webapp/BOT_ID"
    : >"$GH_STUB_STATE/repo_secrets/webapp/BOT_KEY"
    SYNC_REPOS=only:webapp sync --force
    [ "$status" -eq 1 ]
    [[ "$output" == *"webapp var BOT_ID"*"deferred"* ]]
    [[ "$output" == *"webapp secret BOT_KEY"*"deferred"* ]]
    [[ "$output" != *"unbound variable"* ]]
    run ! grep -q 'delete' "$GH_STUB_STATE/log"
}

@test "a narrowed run leaves an @adopt alone that none of its repos carries" {
    # webapp is public: the org copy covers it, so an unresolvable
    # @adopt is the org run's MANUAL, not this one's.
    cat >"$SYNC_CREDENTIALS_CONF" <<'CONF'
ORG="acme"
MANAGED_APPS=("the-bot")
CREDENTIALS=("var|BOARD|all|@adopt")
CONF
    rm -rf "$GH_STUB_STATE"/{org_vars,org_secrets,repo_vars,repo_secrets}
    SYNC_REPOS=only:webapp sync
    [ "$status" -eq 0 ]
    [[ "$output" != *"BOARD"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "a narrowed --seed is refused before anything is read or written" {
    # --seed snapshots the whole org; a narrowed run skips the snapshot,
    # and the per-repo phase would then apply fixes in seed mode.
    rm "$GH_STUB_STATE/repo_vars/vault/BOT_ID"
    SYNC_REPOS=only:vault sync --seed
    [ "$status" -eq 2 ]
    [[ "$output" == *"SYNC_REPOS"*"--seed"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
    [ ! -d "$SYNC_CREDENTIALS_SECRETS_DIR/state" ]
}

@test "an only: scope naming a repo the listing lacks is MANUAL, not converged" {
    SYNC_REPOS=only:webap sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  webap: named by SYNC_REPOS but not in the org's repo listing"* ]]
    [[ "$output" != *"Converged"* ]]
    [ ! -s "$GH_STUB_STATE/log" ]
}

@test "an only: scope in the wrong case is MANUAL and names the listed spelling" {
    SYNC_REPOS=only:WebApp sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"MANUAL  WebApp: named by SYNC_REPOS"*"the listing has 'webapp'"* ]]
    [[ "$output" != *"Converged"* ]]
}

@test "a listed repo is converged while its misspelt neighbour is MANUAL" {
    SYNC_REPOS=only:vault,vualt sync --dry-run
    [ "$status" -eq 1 ]
    [[ "$output" == *"== repo: vault"* ]]
    [[ "$output" == *"MANUAL  vualt: named by SYNC_REPOS"* ]]
    [[ "$output" != *"MANUAL  vault"* ]]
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

@test "a seed that misses a declared private repo beside a refused read exits 3" {
    printf 'webapp public 101\n' >"$GH_STUB_STATE/repos"
    echo '403 orgs/acme/actions/variables' >"$GH_STUB_STATE/refuse"
    sync --seed
    [ "$status" -eq 3 ]
    [[ "$output" == *"UNREAD  vault (orgs/acme/repos): org.yml declares it private"* ]]
    [[ "$output" == *"UNREAD  the org's variables (orgs/acme/actions/variables): Resource not accessible by integration (HTTP 403)"* ]]
}
