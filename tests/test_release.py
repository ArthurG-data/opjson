import os
import shutil
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def repo_with_tags(tmp_path, *tags):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    for t in tags:
        subprocess.run(["git", "-C", str(tmp_path), "tag", t], check=True)
    return tmp_path


def test_next_version_sorts_by_version(tmp_path):
    repo = repo_with_tags(tmp_path, "v0.9.3", "v0.10.1", "v0.4.0")
    out = subprocess.run([TOOLS / "next_version.sh"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.10.2"


def test_latest_is_the_highest_release_tag(tmp_path):
    repo = repo_with_tags(tmp_path, "v0.9.3", "v0.10.1", "v0.4.0", "data-2026")
    out = subprocess.run([TOOLS / "next_version.sh", "--latest"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.10.1"


def test_next_version_ignores_prerelease_tags(tmp_path):
    repo = repo_with_tags(tmp_path, "v0.5.4", "v0.6.0-rc1")
    out = subprocess.run([TOOLS / "next_version.sh", "--latest"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.5.4"
    out = subprocess.run([TOOLS / "next_version.sh"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.5.5"

    subprocess.run(["git", "-C", str(repo), "tag", "v0.6.0"], check=True)
    out = subprocess.run([TOOLS / "next_version.sh", "--latest"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.6.0"
    out = subprocess.run([TOOLS / "next_version.sh"], cwd=repo, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "v0.6.1"


def test_next_version_without_a_tag_fails(tmp_path):
    repo = repo_with_tags(tmp_path)
    out = subprocess.run([TOOLS / "next_version.sh"], cwd=repo, capture_output=True, text=True)
    assert out.returncode == 1 and "no release tag to follow" in out.stderr


def run_release(tmp_path, release_exists, tag="v1.2.3", existing_tags=("v1.2.2",)):
    """Run tools/release.sh <tag> abc123 with a uv that writes assets, their SHA256SUMS and a file an older
    build left in dist/, and a gh that records its arguments. Returns the uv and gh calls."""
    repo, bin_dir = tmp_path / "repo", tmp_path / "bin"
    repo_with_tags(repo, *existing_tags)
    (repo / "tools").mkdir(parents=True)
    bin_dir.mkdir()
    shutil.copy(TOOLS / "release.sh", repo / "tools" / "release.sh")
    (bin_dir / "uv").write_text(f"""#!/usr/bin/env bash
echo "$*" >> {tmp_path}/uv.log
mkdir -p dist
case "$*" in
  *tools/build.py*)
    printf '{{"meta": {{"date": "2026-12-13"}}}}' > dist/AllSets.json
    touch dist/a.json dist/a.json.gz dist/Old.json
    printf '%s  a.json\\n%s  a.json.gz\\n' 1111 2222 > dist/SHA256SUMS
    ;;
  *tools/changelog.py*)
    touch dist/Changes.json dist/Changes.json.gz dist/CHANGES.md
    ;;
  *tools/package.py*)
    touch dist/opjson.sqlite.gz
    printf '%s  a.json\\n%s  a.json.gz\\n%s  opjson.sqlite.gz\\n' 1111 2222 3333 > dist/SHA256SUMS
    ;;
esac
""")
    (bin_dir / "gh").write_text(f"""#!/usr/bin/env bash
echo "$*" >> {tmp_path}/gh.log
[ "$1 $2" != "release view" ] || [ {int(release_exists)} = 1 ]
""")
    for tool in ("uv", "gh"):
        (bin_dir / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    subprocess.run([repo / "tools" / "release.sh", tag, "abc123"], cwd=tmp_path, env=env, check=True)
    return [(tmp_path / f"{tool}.log").read_text().splitlines() for tool in ("uv", "gh")]


def test_release_builds_the_tag_and_creates_its_release_with_every_asset_sha256sums_lists(tmp_path):
    uv, gh = run_release(tmp_path, release_exists=False)
    assert uv == [
        "run python tools/build.py --version 1.2.3",
        "run python tools/changelog.py --since v1.2.2 --version 1.2.3 --date 2026-12-13",
        "run python tools/package.py",
    ]
    assert gh[-1].split() == [
        "release", "create", "v1.2.3", "dist/SHA256SUMS", "dist/a.json", "dist/a.json.gz", "dist/opjson.sqlite.gz",
        "--generate-notes", "--target", "abc123",
    ]


def test_release_marks_prerelease_tags_without_advancing_latest(tmp_path):
    uv, gh = run_release(tmp_path, release_exists=False, tag="v0.6.0-rc1", existing_tags=("v0.5.4", "v0.6.0-rc1"))
    assert uv[1] == "run python tools/changelog.py --since v0.5.4 --version 0.6.0-rc1 --date 2026-12-13"
    assert gh[-1].split() == [
        "release", "create", "v0.6.0-rc1", "dist/SHA256SUMS", "dist/a.json", "dist/a.json.gz", "dist/opjson.sqlite.gz",
        "--generate-notes", "--prerelease", "--latest=false", "--target", "abc123",
    ]


def test_release_final_tag_diffs_against_previous_final_tag_not_rc(tmp_path):
    uv, gh = run_release(tmp_path, release_exists=False, tag="v0.6.0", existing_tags=("v0.5.4", "v0.6.0-rc1", "v0.6.0"))
    assert uv[1] == "run python tools/changelog.py --since v0.5.4 --version 0.6.0 --date 2026-12-13"
    assert "--prerelease" not in gh[-1]
    assert "--latest=false" not in gh[-1]


def test_release_replaces_the_assets_of_a_release_that_exists(tmp_path):
    _, gh = run_release(tmp_path, release_exists=True)
    assert gh[-1].split() == [
        "release", "upload", "v1.2.3", "dist/SHA256SUMS", "dist/a.json", "dist/a.json.gz", "dist/opjson.sqlite.gz",
        "--clobber",
    ]
