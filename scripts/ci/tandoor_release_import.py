"""Exercise explicit release model extraction with the public debug store only."""
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci.tandoor_release import import_release_model, representative_version, require


def check_import(driver, app, work):
    env = driver.sanitized_env(work)
    project = work / "project"
    driver.checkout(app, project, env, None)
    # The pinned driver clones committed files only. Keep the stand-in outside
    # the checkout, just like the upload store in the protected comparison.
    public = project / "androidApp/debug-signing.ks"
    require(public.is_file() and not public.is_symlink() and public.resolve().is_relative_to(project.resolve()))
    store = work / "upload.jks"
    shutil.copyfile(public, store)
    import_release_model(driver, project, env, store, "androiddebugkey", representative_version(project))


if __name__ == "__main__":
    os.umask(0o077)
    workspace = Path(os.environ["GITHUB_WORKSPACE"])
    sys.path.insert(0, str(workspace / "tandoor/engine/tests"))
    import homesafe_release as driver

    print("Checking explicit release import with the public debug store", flush=True)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            check_import(driver, workspace / "app", Path(scratch).resolve())
    except Exception:
        sys.exit("Explicit release import blocked at the last reported stage.")
    print("Explicit release model and offline check passed. No bundles built or signed.")
