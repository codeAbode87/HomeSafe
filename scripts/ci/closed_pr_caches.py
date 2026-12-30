"""Delete the Actions caches of closed pull requests (.github/workflows/cache-cleanup.yml).

Only caches under refs/pull/<number>/merge, and only once GitHub says that pull request is closed.
"""
import json
import os
import re
import subprocess


def api(*args):
    return subprocess.run(["gh", "api", *args], check=True, stdout=subprocess.PIPE, text=True, timeout=60).stdout


def caches(repo):
    # List everything before deleting: deleting while paging would skip entries.
    out = api("--paginate", f"repos/{repo}/actions/caches?per_page=100",
              "--jq", ".actions_caches[] | {id, ref, size_in_bytes}")
    return [json.loads(line) for line in out.splitlines()]


def main(repo):
    found = {}
    for cache in caches(repo):
        if match := re.fullmatch(r"refs/pull/([1-9][0-9]*)/merge", cache["ref"]):
            found.setdefault(int(match[1]), []).append(cache)
    freed = count = failed = 0
    for number, entries in sorted(found.items()):
        try:
            if api(f"repos/{repo}/pulls/{number}", "--jq", ".state").strip() != "closed":
                continue
        except subprocess.CalledProcessError:
            failed += 1
            continue
        for cache in entries:
            try:
                api("--method", "DELETE", f"repos/{repo}/actions/caches/{int(cache['id'])}")
            except subprocess.CalledProcessError:
                # GitHub may have deleted it meanwhile. The next run looks again.
                failed += 1
                continue
            freed += cache["size_in_bytes"]
            count += 1
    print(f"Deleted {count} caches of closed pull requests ({freed / 1e9:.1f} GB)")
    if failed:
        print(f"::warning::{failed} requests failed; the next run tries again")


if __name__ == "__main__":
    main(os.environ["GITHUB_REPOSITORY"])
