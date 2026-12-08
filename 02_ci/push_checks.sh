#!/bin/bash
# Publish checks-repo/ to the lab Gitea and import it into Infrahub.
set -euo pipefail

GITEA_URL="http://localhost:3000"
GITEA_USER="lab"
GITEA_PASSWORD="labpassword1"
REPOSITORY="network-checks"

usage() {
  cat <<USAGE
Usage: $(basename "$0") [-h]

Publish 02_ci/checks-repo/ to the lab Gitea ($GITEA_URL/$GITEA_USER/$REPOSITORY),
then add it to Infrahub as a read-only repository, or move it to the new commit,
and wait until Infrahub has imported the three checks.

Run it again after every change in checks-repo/. Create the demo branches after
the import: a branch created before it keeps the old checks until you rebase it.

Example:
  ./02_ci/push_checks.sh
USAGE
}

step() {
  if [[ -t 1 ]]; then
    printf '\n\033[1;34m==> %s\033[0m\n' "$1"
  else
    printf '\n==> %s\n' "$1"
  fi
}

if (( $# > 0 )); then
  [[ $1 == "-h" || $1 == "--help" ]] && { usage; exit 0; }
  usage >&2
  exit 1
fi

cd "$(dirname "$0")/.."

step "Gitea user $GITEA_USER"
if docker compose -p infrahub-talk exec -T -u git gitea gitea admin user list | grep -qw "$GITEA_USER"; then
  echo "exists"
else
  docker compose -p infrahub-talk exec -T -u git gitea gitea admin user create \
    --username "$GITEA_USER" --password "$GITEA_PASSWORD" --email lab@example.com --must-change-password=false
fi

step "Gitea repository $REPOSITORY"
status=$(curl -s -o /dev/null -w '%{http_code}' -u "$GITEA_USER:$GITEA_PASSWORD" "$GITEA_URL/api/v1/repos/$GITEA_USER/$REPOSITORY")
if [[ $status == "200" ]]; then
  echo "exists"
else
  if ! curl -sf -u "$GITEA_USER:$GITEA_PASSWORD" -H 'Content-Type: application/json' \
    -d "{\"name\": \"$REPOSITORY\", \"private\": false}" "$GITEA_URL/api/v1/user/repos" > /dev/null; then
    echo "Gitea refused to create $REPOSITORY (HTTP $status on the lookup): is the gitea container up?" >&2
    exit 1
  fi
  echo "created"
fi

step "Push checks-repo/"
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
# -L copies the files that checks-repo/ links from labkit/: Gitea must get real files, not links.
cp -rL 02_ci/checks-repo/. "$workdir"
find "$workdir" -name __pycache__ -prune -exec rm -rf {} +
git -C "$workdir" init -q -b main
git -C "$workdir" add .
# A global signing setting of the reader would prompt for a key on this throwaway commit.
git -C "$workdir" -c user.name=lab -c user.email=lab@example.com -c commit.gpgsign=false commit -q -m "lab checks"
# Each push is a fresh snapshot of checks-repo/: the lab keeps no history in Gitea.
git -C "$workdir" push -q --force "${GITEA_URL/:\/\//://$GITEA_USER:$GITEA_PASSWORD@}/$GITEA_USER/$REPOSITORY.git" main
commit=$(git -C "$workdir" rev-parse HEAD)
echo "commit $commit"

step "Import into Infrahub"
./run.sh python /lab/02_ci/import_checks.py --commit "$commit" 2>&1 | grep -v '^ Container '
