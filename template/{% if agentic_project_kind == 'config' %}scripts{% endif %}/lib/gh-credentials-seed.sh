#!/usr/bin/env bash
# Snapshot the readable online state as a declaration draft.
#
# `--seed` is how a repo joins the sync: it prints what is already
# there in the config's own grammar, so the first declaration is
# transcribed rather than guessed.
#
# The caller owns the declaration tables, the live state and the
# reporters. Sourced, never executed.

seed_credentials() {
    # Snapshot everything READABLE into .secrets/state/ — org and repo
    # variables with values, secret names, app installations — so values
    # never travel by clipboard and a later run can be compared against
    # what was true today. Secret CONTENT cannot be read back from GitHub
    # by design; for that, empty placeholders are laid out to save the
    # material into.
    # A listing the forge refused is UNREAD and leaves its file out: an
    # empty snapshot would later read as "nothing was there".
    local listing
    if [[ "$MODE" == "seed" ]]; then
        mkdir -p "$STATE_DIR/repos"

        if org_vars_live listing; then
            awk -F'|' 'NF { print $1 "=" substr($0, length($1) + length($2) + 3) }' \
                <<<"$listing" >"$STATE_DIR/org-vars.env"
            awk -F'|' 'NF { print $1 " " $2 }' <<<"$listing" >"$STATE_DIR/org-vars-visibility.txt"
        fi
        org_secrets_live listing && awk 'NF' <<<"$listing" | tr '|' ' ' >"$STATE_DIR/org-secrets.txt"
        while read -r repo _ _; do
            [[ -z "$repo" ]] && continue
            repo_vars_live listing "$repo" && awk 'NF' <<<"$listing" >"$STATE_DIR/repos/$repo.vars.env"
            repo_secrets_live listing "$repo" && awk 'NF' <<<"$listing" >"$STATE_DIR/repos/$repo.secrets.txt"
        done <<<"$REPOS"
        apps_live listing '.installations[] | "\(.app_slug) \(.repository_selection)"' &&
            awk 'NF' <<<"$listing" >"$STATE_DIR/apps.txt"

        for name in "${C_NAMES[@]}"; do
            [[ "${C_KIND[$name]}" == "secret" ]] || continue
            file="$SECRETS_DIR/${C_VALUE[$name]}"
            [[ -e "$file" ]] || : >"$file"
        done
        cat >"$SECRETS_DIR/README.md" <<'EOF'
# Credential material and state for sync-gh-actions-credentials.sh

state/ is the snapshot of everything READABLE online at seed time:
variables with their values (and org visibility), secret names, app
installations. Re-seed any time; diff two snapshots to see what
changed out-of-band.

The top-level files are secret MATERIAL, one per secret, named in
scripts/actions-credentials.conf. Seeded EMPTY — the sync refuses to
upload an empty file, so nothing happens until real material replaces
it. Save, don't paste: e.g. download the app key straight into place.

This directory is gitignored. Nothing in it ever leaves this machine
except through `gh secret set`.
EOF
        echo "Seeded $SECRETS_DIR (snapshot in state/, placeholders at top level)."
        echo "Fill the placeholder files, then run --dry-run."
        seed_verdict
    fi
}
