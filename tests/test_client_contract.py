"""Compatibility with the client chosen by HA and the isolated 0.3.1 regression job."""

import inspect
import json
from importlib.metadata import version
from pathlib import Path

import homeassistant
from aiomelcloudhome import MelCloudHomeAuth
from packaging.requirements import Requirement


def test_official_client_is_installed_even_without_an_official_entry():
    manifest = json.loads(Path("custom_components/melcloud_diagnostics/manifest.json").read_text())
    assert "melcloud_home" in manifest["after_dependencies"]
    assert not any("aiomelcloudhome" in req for req in manifest.get("requirements", []))
    upstream = Path(homeassistant.__file__).parent / "components/melcloud_home/manifest.json"
    requirements = [Requirement(r) for r in json.loads(upstream.read_text())["requirements"]]
    client = next(r for r in requirements if r.name == "aiomelcloudhome")
    assert client.specifier
    inspect.signature(MelCloudHomeAuth).bind("demo", "synthetic", session=object())
    assert inspect.iscoroutinefunction(MelCloudHomeAuth.async_get_access_token)
    if version("aiomelcloudhome") in client.specifier:
        from importlib import import_module

        from homeassistant.components.melcloud_home import PLATFORMS

        for name in PLATFORMS:
            import_module(f"homeassistant.components.melcloud_home.{name}")
    else:
        # A separate tooling job exercises the pre-existing client without the
        # official platforms, whose own dependency is selected by HA at runtime.
        assert version("aiomelcloudhome") == "0.3.1"
