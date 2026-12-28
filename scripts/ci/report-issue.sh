#!/usr/bin/env bash
# Puts a nightly run's report in an issue: a comment on the open issue with that title, or a new one.
#
# Usage: scripts/ci/report-issue.sh TITLE BODY.md     (GH_TOKEN with issues: write)
set -euo pipefail

title="$1"
body="$2"
issue="$(gh issue list --state open --search "in:title \"$title\"" --json number,title |
  jq --arg title "$title" 'map(select(.title == $title)) | first | .number // empty')"
if [ -n "$issue" ]; then
  gh issue comment "$issue" --body-file "$body"
else
  gh issue create --title "$title" --body-file "$body"
fi
