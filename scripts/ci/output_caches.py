"""Delete old compiled outputs from the Actions caches (.github/actions/tandoor-outputs saves them on main).

A pull request restores the newest entry of a variant family alone, so the ones before it only fill GitHub's 10 GB.
The second newest stays for a branch that still has the previous engine. --all deletes every one. Only main's are
listed: an entry with such a name in a pull request's own scope must not push them out.
"""
import argparse
import json
import os
import re
import subprocess

KEEP = 2


def api(*args):
    return subprocess.run(["gh", "api", *args], check=True, stdout=subprocess.PIPE, text=True, timeout=60).stdout


def surplus(caches, keep):
    families = {}
    for cache in caches:
        if match := re.match(r"homesafe-tandoor-outputs-v\d+-([A-Za-z]+)-", cache["key"]):
            families.setdefault(match[1], []).append(cache)
    return [cache for found in families.values()
            for cache in sorted(found, key=lambda c: (c["created_at"], c["id"]), reverse=True)[keep:]]


def main(repo, keep):
    # List everything before deleting: deleting while paging would skip entries.
    out = api("--paginate", f"repos/{repo}/actions/caches?per_page=100&ref=refs/heads/main&key=homesafe-tandoor-outputs-",
              "--jq", ".actions_caches[] | {id, key, created_at, size_in_bytes}")
    freed = failed = 0
    old = surplus([json.loads(line) for line in out.splitlines()], keep)
    for cache in old:
        try:
            api("--method", "DELETE", f"repos/{repo}/actions/caches/{int(cache['id'])}")
            freed += cache["size_in_bytes"]
        except subprocess.CalledProcessError:
            failed += 1
    print(f"Deleted {len(old) - failed} old entries of compiled outputs ({freed / 1e9:.1f} GB)")
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true")
    everything = parser.parse_args().all
    if main(os.environ["GITHUB_REPOSITORY"], 0 if everything else KEEP):
        print("::warning::Some entries could not be deleted")
        # Entries nobody trusts must not stay unnoticed. Old ones go next time.
        raise SystemExit(1 if everything else 0)
