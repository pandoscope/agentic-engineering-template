# An org file for the stubbed org acme, in the shape the pandoscope CLI writes
# org.yml: the reconcilers read which repos it declares private
# (scripts/lib/private-repos.sh). Loaded by the reconcilers' tests.
#
#     org_file webapp:public vault    webapp public, vault private
#     org_file                        an org file with no repos

# Write the org file to $SYNC_ORG_FILE, one entry per argument; a
# name with `:public` declares `private: false`.
org_file() {
    local repo
    {
        printf 'org: acme\nagent: the-agent\nrepos:\n'
        for repo in "$@"; do
            printf '  - name: %s\n    kind: code\n    purpose: A repo of the test org.\n' "${repo%:public}"
            if [[ "$repo" == *:public ]]; then printf '    private: false\n'; fi
        done
    } >"$SYNC_ORG_FILE"
}
