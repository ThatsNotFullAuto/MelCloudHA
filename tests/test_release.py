"""Offline release gate tests. All GitHub traffic is simulated, no credentials required."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from awesomeversion import AwesomeVersion
from packaging.version import Version

from tools.publish_release import publish, release_plan, version_metadata

TAG = "v1.0.0-rc.3"
SHA = "a" * 40
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def packages(tmp_path_factory):
    folder = tmp_path_factory.mktemp("release")
    subprocess.run(
        [sys.executable, "tools/build_release.py", "--output-dir", str(folder)],
        check=True,
        capture_output=True,
    )
    return folder


class GitHub:
    def __init__(self, *, exists=False, corrupt=False, fail_upload=False, sha=SHA):
        self.calls = []
        self.release = None
        self.exists, self.corrupt, self.fail_upload, self.sha = exists, corrupt, fail_upload, sha

    def __call__(self, method, url, payload=None, **kwargs):
        self.calls.append((method, url, deepcopy(payload)))
        if "/releases/tags/" in url:
            return {"id": 1} if self.exists else None
        if "/git/ref/tags/" in url:
            return {"object": {"type": "commit", "sha": self.sha}}
        if url.endswith("/branches/main"):
            return {"commit": {"sha": self.sha}}
        if method == "POST" and url.endswith("/releases"):
            self.release = deepcopy(payload) | {
                "id": 7,
                "assets": [],
                "upload_url": "https://uploads.github.com/repos/synthetic/repository/releases/7/assets{?name}",
                "html_url": "https://github.com/synthetic/repository/releases/tag/" + TAG,
            }
        elif method == "POST":
            if self.fail_upload:
                raise RuntimeError("synthetic upload failure")
            name = parse_qs(urlparse(url).query)["name"][0]
            self.release["assets"].append(
                {
                    "name": name,
                    "state": "uploaded",
                    "size": len(payload),
                    "digest": "sha256:"
                    + ("0" * 64 if self.corrupt else hashlib.sha256(payload).hexdigest()),
                }
            )
        elif method == "PATCH":
            self.release.update(payload)
        return deepcopy(self.release)


def test_version_is_equivalent_for_python_homeassistant_and_tag(packages):
    manifest = json.loads(
        (ROOT / "custom_components/melcloud_diagnostics/manifest.json").read_text()
    )
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert manifest["version"] == TAG[1:]
    assert project["project"]["version"] == TAG[1:].replace("-rc.", "rc")
    assert Version(manifest["version"]) == Version(project["project"]["version"])
    assert AwesomeVersion(manifest["version"]).valid and not AwesomeVersion(manifest["version"]).beta
    assert AwesomeVersion(manifest["version"]).release_candidate == ("-rc." in TAG)
    assert AwesomeVersion("0.5.1") < AwesomeVersion(manifest["version"]) == AwesomeVersion(TAG[1:])
    metadata, assets, notes = release_plan(TAG, dist=packages)
    assert metadata["prerelease"] == ("-rc." in TAG)
    assert "Nessun collaudo" in notes and len(assets) == 3


@pytest.mark.parametrize(
    "tag,python,prerelease",
    [
        ("v0.2.1", "0.2.1", False),
        ("v0.3.0-beta.1", "0.3.0b1", True),
        ("v0.3.0-rc.2", "0.3.0rc2", True),
        ("v0.3.0", "0.3.0", False),
        ("v0.4.0", "0.4.0", False),
        ("v0.4.1", "0.4.1", False),
    ],
)
def test_stable_and_prerelease_are_explicitly_distinguished(tag, python, prerelease):
    assert version_metadata(tag, tag[1:], python, tag[1:])["prerelease"] is prerelease


@pytest.mark.parametrize(
    "values",
    [
        (TAG, "0.5.1", "0.5.1b1", "0.5.1-beta.1"),
        (TAG, "0.5.1-beta.1", "0.5.1", "0.5.1-beta.1"),
        (TAG, "0.5.1-beta.1", "0.5.1b1", "0.5.0"),
        ("v0.3.0-nightly", "0.3.0-nightly", "0.3.0.dev1", "0.3.0-nightly"),
    ],
)
def test_inconsistent_or_unrecognized_versions_block_publication(values):
    with pytest.raises(ValueError):
        version_metadata(*values)


def test_release_is_draft_until_verified_only_stable_becomes_latest(packages):
    api = GitHub()
    result = publish(TAG, "synthetic/repository", SHA, api, dist=packages)
    create = next(
        payload
        for method, url, payload in api.calls
        if method == "POST" and url.endswith("/releases")
    )
    preview = "-rc." in TAG
    assert create["draft"] is True and create["prerelease"] is preview
    assert create["make_latest"] == ("false" if preview else "true")
    assert result["prerelease"] is preview and result["draft"] is False
    assert {a["name"] for a in result["assets"]} == {
        f"melcloud-diagnostics-{TAG[1:]}.zip",
        "melcloud_diagnostics.zip",
        "SHA256SUMS",
    }
    assert [method for method, _, _ in api.calls].count("PATCH") == 1


@pytest.mark.parametrize("flags", [{"corrupt": True}, {"fail_upload": True}])
def test_upload_or_digest_failure_never_publishes_draft(packages, flags):
    api = GitHub(**flags)
    with pytest.raises((ValueError, RuntimeError)):
        publish(TAG, "synthetic/repository", SHA, api, dist=packages)
    assert api.release["draft"] is True
    assert not any(method == "PATCH" for method, _, _ in api.calls)


@pytest.mark.parametrize("flags", [{"exists": True}, {"sha": "b" * 40}])
def test_existing_release_or_wrong_commit_is_never_modified(packages, flags):
    api = GitHub(**flags)
    with pytest.raises(ValueError):
        publish(TAG, "synthetic/repository", SHA, api, dist=packages)
    assert all(method == "GET" for method, _, _ in api.calls)


def test_bad_checksum_blocks_before_any_remote_action(packages, tmp_path):
    for path in packages.iterdir():
        shutil.copy2(path, tmp_path / path.name)
    (tmp_path / "melcloud_diagnostics.zip").write_bytes(b"synthetic corruption")
    api = GitHub()
    with pytest.raises(ValueError):
        publish(TAG, "synthetic/repository", SHA, api, dist=tmp_path)
    assert api.calls == []


def test_packages_are_reproducible_and_contain_no_local_paths(packages, tmp_path):
    subprocess.run(
        [sys.executable, "tools/build_release.py", "--output-dir", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    for name in ("melcloud_diagnostics.zip", f"melcloud-diagnostics-{TAG[1:]}.zip", "SHA256SUMS"):
        assert (packages / name).read_bytes() == (tmp_path / name).read_bytes()
    with zipfile.ZipFile(packages / "melcloud_diagnostics.zip") as archive:
        assert archive.testzip() is None
        assert not any(
            "codex.txt" in name or "private-captures" in name or name.startswith("dist/")
            for name in archive.namelist()
        )


def test_release_contains_all_authentic_screenshots(packages):
    from PIL import Image

    names = {
        "dashboard-preview.png", "wizard-preview.png", "support-preview.png",
        "diagnostics-collaudo-start.png", "diagnostics-collaudo-running.png",
        "diagnostics-collaudo-complete.png", "diagnostics-collaudo-partial.png",
        "diagnostics-collaudo-interrupted.png", "diagnostics-collaudo-running-mobile.png",
        "diagnostics-collaudo-running-mobile-dark.png", "diagnostics-collaudo-running-dark.png",
        "rc-overview-mobile.png", "rc-efficiency.png", "rc-history-dark.png", "rc-support.png",
    }
    assert {p.name for p in (ROOT / "docs/images").glob("*.png")} == names
    with zipfile.ZipFile(packages / f"melcloud-diagnostics-{TAG[1:]}.zip") as archive:
        for name in names:
            path = ROOT / "docs/images" / name
            assert archive.read("docs/images/" + name) == path.read_bytes()
            assert path.stat().st_size < 2 * 1024 * 1024
            with Image.open(path) as picture:
                assert picture.width == (390 if "mobile" in name else 1440)
                assert not {"exif", "Description", "Comment"} & picture.info.keys()
                picture.verify()


def test_release_image_links_are_pinned_to_its_tag_and_present(packages):
    _, _, notes = release_plan(TAG, dist=packages)
    links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", notes)
    assert links
    prefix = f"https://raw.githubusercontent.com/ThatsNotFullAuto/MelCloudHA/{TAG}/"
    for link in links:
        assert link.startswith(prefix)
        assert (ROOT / link.removeprefix(prefix)).is_file()


def test_source_archive_documentation_order_is_lexical_on_all_platforms(packages):
    with zipfile.ZipFile(packages / f"melcloud-diagnostics-{TAG[1:]}.zip") as archive:
        paths = [name for name in archive.namelist() if name.startswith("docs/")]
        assert paths == sorted(paths)
