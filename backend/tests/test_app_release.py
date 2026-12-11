"""Release preparation aligns embedded app versions without changing source tags."""

import base64
import gzip
import importlib.util
import json
import os
import plistlib
import runpy
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("has_wrapper", [False, True], ids=["legacy-tree", "current-tree"])
@pytest.mark.parametrize(("build_status", "check_status"), [(0, 0), (9, 0), (0, 7)])
def test_linux_release_builds_old_tags_and_keeps_current_validation(
    tmp_path: Path, has_wrapper: bool, build_status: int, check_status: int
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    steps = workflow["jobs"]["desktop"]["steps"]
    selector = next(step for step in steps if step.get("id") == "linux-build")
    action = next(step for step in steps if "tauriScript" in step.get("with", {}))
    assert selector["if"] == "runner.os == 'Linux'"
    assert steps.index(selector) < steps.index(action)
    assert action["with"]["tauriScript"] == "${{ steps.linux-build.outputs.command }}"

    desktop = tmp_path / "desktop"
    desktop.mkdir()
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    if has_wrapper:
        shutil.copy(ROOT / "scripts/build_linux_desktop_release.sh", scripts)
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, status in (("bunx", build_status), ("python3", check_status)):
        tool = tools / name
        tool.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "$COMMAND_LOG/{name}"\nexit {status}\n')
        tool.chmod(0o755)
    output = tmp_path / "output"
    environment = os.environ | {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "COMMAND_LOG": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
    }
    selected = subprocess.run(
        ["/bin/bash", "-c", selector["run"]],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert ("::warning::" in selected.stdout) is not has_wrapper
    command = output.read_text().strip().removeprefix("command=")
    arguments = ["build", "--target", "x86_64-unknown-linux-gnu", "--", "--locked"]
    result = subprocess.run(
        [*shlex.split(command), *arguments],
        cwd=desktop,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == (build_status or (check_status if has_wrapper else 0))
    assert (tmp_path / "bunx").read_text().splitlines() == ["tauri", *arguments]
    validation_log = tmp_path / "python3"
    if has_wrapper and not build_status:
        assert validation_log.read_text().splitlines() == [
            "../scripts/check_desktop_installation.py",
            "src-tauri/target/x86_64-unknown-linux-gnu/release/bundle",
            "--appimage-only",
        ]
    else:
        assert not validation_log.exists()


def test_release_versions_include_apple_extensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location(
        "prepare_app_release", ROOT / "scripts/prepare_app_release.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for app in ("desktop", "mobile"):
        folder = tmp_path / app / "src-tauri"
        folder.mkdir(parents=True)
        (folder / "tauri.conf.json").write_text('{"version":"0.1.0"}')
        (folder / "Cargo.toml").write_text('[package]\nversion = "0.1.0"\n')
        (folder / "Cargo.lock").write_text(
            f'[[package]]\nname = "agenticos-{app}"\nversion = "0.1.0"\n'
        )
    apple = tmp_path / "mobile/src-tauri/gen/apple"
    apple.mkdir(parents=True)
    (apple / "project.yml").write_text(
        '    MARKETING_VERSION: 0.1.0\n    CURRENT_PROJECT_VERSION: "0.1.0"\n        CFBundleVersion: "0.1.0"\n        aps-environment: development\n'
    )
    for target in ("app", "widgets", "share"):
        folder = apple / target
        folder.mkdir()
        (folder / "Info.plist").write_bytes(plistlib.dumps({"CFBundleVersion": "old"}))
        (folder / "project.pbxproj").write_text(
            "MARKETING_VERSION = 0.1.0;\nCURRENT_PROJECT_VERSION = 0.1.0;"
        )
    (apple / "app/app.entitlements").write_bytes(plistlib.dumps({"aps-environment": "development"}))
    app_entitlements = apple / "app/agenticos-mobile_iOS.entitlements"
    app_entitlements.write_bytes(plistlib.dumps({}))
    monkeypatch.setenv("BUILD_NUMBER", "412")
    module.prepare(tmp_path, "v1.8.3")
    assert (
        json.loads((tmp_path / "desktop/src-tauri/tauri.conf.json").read_text())["version"]
        == "1.8.3"
    )
    for target in ("app", "widgets", "share"):
        info = plistlib.loads((apple / target / "Info.plist").read_bytes())
        assert info == {"CFBundleVersion": "412", "CFBundleShortVersionString": "1.8.3"}
        assert "CURRENT_PROJECT_VERSION = 412;" in (apple / target / "project.pbxproj").read_text()
    assert (
        plistlib.loads((apple / "app/app.entitlements").read_bytes())["aps-environment"]
        == "production"
    )
    assert plistlib.loads(app_entitlements.read_bytes())["aps-environment"] == "production"
    actual_apple = ROOT / "mobile/src-tauri/gen/apple"
    actual_entitlements = actual_apple / "agenticos-mobile_iOS/agenticos-mobile_iOS.entitlements"
    assert plistlib.loads(actual_entitlements.read_bytes())["aps-environment"] == "development"
    assert (
        "agenticos-mobile_iOS/agenticos-mobile_iOS.entitlements"
        in (actual_apple / "agenticos-mobile.xcodeproj/project.pbxproj").read_text()
    )
    with pytest.raises(ValueError, match="stable"):
        module.prepare(tmp_path, "v1.8.3-beta.1")
    monkeypatch.setenv("BUILD_NUMBER", "invalid")
    with pytest.raises(ValueError, match="build number"):
        module.prepare(tmp_path, "v1.8.3")


def test_ios_targets_and_shared_storage_use_the_same_app_group() -> None:
    mobile = ROOT / "mobile/src-tauri"
    apple = mobile / "gen/apple"
    project = yaml.safe_load((apple / "project.yml").read_text())
    group_key = "com.apple.security.application-groups"
    expected_group = "group.co.vstorm.agenticos.ios"
    target_entitlements = [
        target["entitlements"] for target in project["targets"].values() if "entitlements" in target
    ]
    assert len(target_entitlements) == 3
    for target in target_entitlements:
        assert target["properties"][group_key] == [expected_group]
        plist = plistlib.loads((apple / target["path"]).read_bytes())
        assert plist[group_key] == [expected_group]

    shared = (mobile / "ios/Sources/AgenticOSNative/Shared/Shared.swift").read_text()
    assert f'public static let id = "{expected_group}"' in shared


def test_homebrew_cask_hashes_both_architectures_and_refuses_ambiguity(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "homebrew_cask", ROOT / "scripts/homebrew_cask.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for arch in ("aarch64", "x64"):
        (tmp_path / f"AgenticOS_1.8.3_{arch}.dmg").write_bytes(b"verified artifact")
    result = module.cask(tmp_path, "v1.8.3")
    assert result.count("sha256") == 2
    assert 'version "1.8.3"' in result
    assert "AgenticOS_1.8.3_aarch64.dmg" in result
    # An unnotarized app installed by Homebrew keeps its quarantine flag, which
    # makes Gatekeeper refuse it, so the cask clears it from the installed app.
    assert 'args: ["-dr", "com.apple.quarantine", "#{appdir}/AgenticOS.app"]' in result
    (tmp_path / "duplicate_aarch64.dmg").write_bytes(b"other")
    with pytest.raises(ValueError, match="exactly one"):
        module.cask(tmp_path, "v1.8.3")


def test_mobile_publication_is_opt_in_without_disabling_ci_builds() -> None:
    release = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    builds = yaml.safe_load((ROOT / ".github/workflows/apps.yml").read_text())
    jobs = release["jobs"]
    assert jobs["ios"]["if"] == "vars.AGENTICOS_TESTFLIGHT_ENABLED == 'true'"
    assert jobs["android"]["if"] == (
        "!inputs.ios_only && vars.AGENTICOS_MOBILE_RELEASES_ENABLED == 'true'"
    )
    assert "AGENTICOS_MOBILE_RELEASES_ENABLED" not in str(jobs["desktop"])
    for platform in ("android", "ios"):
        job = builds["jobs"][platform]
        assert "if" not in job
        commands = "\n".join(step.get("run", "") for step in job["steps"])
        if platform == "android":
            assert "tauri android build --debug" in commands
        else:
            assert "--target aarch64-sim --no-sign" in commands


def test_ios_only_dispatch_skips_other_release_jobs() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    ios_only = workflow[True]["workflow_dispatch"]["inputs"]["ios_only"]
    assert ios_only["type"] == "boolean"
    assert ios_only["default"] is False
    jobs = workflow["jobs"]
    for name in ("desktop", "arch", "android"):
        assert jobs[name]["if"].startswith("!inputs.ios_only")
    for name in ("updater", "homebrew", "downloads"):
        assert "desktop" in jobs[name]["needs"]
        assert "if" not in jobs[name]
    assert jobs["ios"]["needs"] == "resolve"
    assert jobs["resolve"]["steps"][0]["if"] == (
        "inputs.ios_only && vars.AGENTICOS_TESTFLIGHT_ENABLED != 'true'"
    )


@pytest.mark.parametrize("compressed", [False, True])
def test_ios_configures_manual_signing_from_plain_and_compressed_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compressed: bool
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        step
        for step in workflow["jobs"]["ios"]["steps"]
        if step.get("name") == "Prepare distribution identity and provisioning"
    )
    installer = tmp_path / "install_profiles.py"
    installer.write_text(step["run"].split("python3 - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0])
    security = tmp_path / "security"
    security.write_text("#!/bin/sh\ncat\n")
    security.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    config = Path("mobile/src-tauri/tauri.conf.json")
    config.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / config, config)
    project = config.parent / "gen/apple/agenticos-mobile.xcodeproj/project.pbxproj"
    project.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / project, project)
    monkeypatch.setenv("API_KEY_ID", "EXAMPLE")
    monkeypatch.setenv("API_KEY", "example key")
    team = "ABCD123456"
    monkeypatch.setenv("TEAM_ID", team)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("BUILD_NUMBER", "321")

    profile_ids = {
        f"co.vstorm.agenticos{suffix}": f"00000000-0000-0000-0000-{index:012d}"
        for index, suffix in enumerate(("", ".widgets", ".share"), start=1)
    }
    signed_profiles = {
        profile_id: plistlib.dumps(
            {
                "UUID": profile_id,
                "Entitlements": {"application-identifier": f"{team}.{bundle_id}"},
            }
        )
        for bundle_id, profile_id in profile_ids.items()
    }
    profiles = json.dumps([base64.b64encode(raw).decode() for raw in signed_profiles.values()])
    packed = base64.b64encode(gzip.compress(profiles.encode())).decode()
    monkeypatch.setenv("PROFILES", "" if compressed else profiles)
    monkeypatch.setenv("PROFILES_GZIP", packed if compressed else "")

    runpy.run_path(str(installer))

    assert json.loads(config.read_text())["bundle"]["iOS"]["bundleVersion"] == "321"
    destination = tmp_path / "Library/Developer/Xcode/UserData/Provisioning Profiles"
    for profile_id, raw in signed_profiles.items():
        assert (destination / f"{profile_id}.mobileprovision").read_bytes() == raw
    settings = project.read_text().split("buildSettings = {\n")[1:]
    release_settings = [
        block.partition("\n\t\t\t};\n")[0]
        for block in settings
        if block.partition("\n\t\t\t};\n")[2].startswith("\t\t\tname = release;")
    ]
    for bundle_id, profile_id in profile_ids.items():
        (block,) = [
            block
            for block in release_settings
            if f"PRODUCT_BUNDLE_IDENTIFIER = {bundle_id};" in block
        ]
        assert block.count("CODE_SIGN_IDENTITY =") == 1
        assert "CODE_SIGN_STYLE = Manual;" in block
        assert 'CODE_SIGN_IDENTITY = "Apple Distribution";' in block
        assert f"DEVELOPMENT_TEAM = {team};" in block
        assert f'PROVISIONING_PROFILE_SPECIFIER = "{profile_id}";' in block
    export = plistlib.loads((tmp_path / "ios-export-options.plist").read_bytes())
    assert export == {
        "method": "app-store-connect",
        "destination": "export",
        "signingStyle": "manual",
        "signingCertificate": "Apple Distribution",
        "manageAppVersionAndBuildNumber": False,
        "teamID": team,
        "provisioningProfiles": profile_ids,
    }


def test_ios_archive_and_export_use_local_signing_before_the_authenticated_upload() -> None:
    release = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    steps = {step.get("name"): step for step in release["jobs"]["ios"]["steps"]}
    build = steps["Archive and export IPA with local signing"]
    assert not any(key.startswith("APPLE_API_") for key in build["env"])
    assert "--archive-only --ci -- --locked" in build["run"]
    assert "--build-number" not in build["run"]
    assert "bunx tauri ios build --target aarch64" in build["run"]
    assert "xcrun xcodebuild -exportArchive" in build["run"]
    assert '-exportOptionsPlist "$RUNNER_TEMP/ios-export-options.plist"' in build["run"]
    assert "-allowProvisioningUpdates" not in build["run"]
    upload = steps["Submit to TestFlight processing"]["run"]
    assert 'xcrun altool --upload-package "$IPA"' in upload
    assert '--api-key "$API_KEY" --api-issuer "$API_ISSUER"' in upload


def test_desktop_updater_manifest_has_only_one_writer() -> None:
    release = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    desktop = release["jobs"]["desktop"]
    assert "max-parallel" not in desktop["strategy"]
    action = next(step for step in desktop["steps"] if "uploadUpdaterJson" in step.get("with", {}))
    updater = release["jobs"]["updater"]
    assert set(updater["needs"]) == {"resolve", "desktop"}
    assert "if" not in updater
    assert action["with"]["uploadUpdaterSignatures"] is True
    jobs = dict(release["jobs"])
    arch = jobs.pop("arch")
    assert arch["uses"] == "./.github/workflows/arch-package.yml"
    assert arch["with"]["source_ref"] == "${{ needs.resolve.outputs.commit }}"
    reusable = yaml.safe_load((ROOT / arch["uses"]).read_text())
    for name, job in reusable["jobs"].items():
        # Every reusable job is inspected; another level must be explicitly traversed too.
        assert "uses" not in job
        jobs[f"arch/{name}"] = job
    assert action["with"]["uploadUpdaterJson"] is False
    publishers = [
        name
        for name, job in jobs.items()
        if any(
            'gh release upload "$TAG" "$RUNNER_TEMP/latest.json"' in step.get("run", "")
            for step in job["steps"]
        )
    ]
    assert publishers == ["updater"]


def test_release_jobs_build_the_verified_commit_even_if_the_tag_moves(tmp_path: Path) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    resolver = next(
        step for step in workflow["jobs"]["resolve"]["steps"] if step.get("id") == "release"
    )

    git_bin = shutil.which("git")
    bash_bin = shutil.which("bash")
    assert git_bin is not None and bash_bin is not None

    def git(*args: str) -> str:
        return subprocess.run(
            [git_bin, *args], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-b", "main")
    git("config", "user.email", "release@example.test")
    git("config", "user.name", "Release test")
    git("commit", "--allow-empty", "-m", "verified release")
    verified = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", verified)
    git("tag", "v1.8.3")
    git("checkout", "-b", "unverified")
    git("commit", "--allow-empty", "-m", "unverified replacement")
    replacement = git("rev-parse", "HEAD")
    git("checkout", "main")
    cli = tmp_path / "bin"
    cli.mkdir()
    gh = cli / "gh"
    gh.write_text(
        '#!/bin/sh\ngit update-ref refs/tags/v1.8.3 "$REPLACEMENT_SHA"\n'
        + 'printf \'%s\' \'{"id":123,"draft":false,"prerelease":false}\'\n'
    )
    gh.chmod(0o755)
    output = tmp_path / "output"
    subprocess.run(
        [bash_bin, "-c", resolver["run"]],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{cli}{os.pathsep}{os.environ['PATH']}",
            "TAG": "v1.8.3",
            "GITHUB_REPOSITORY": "example/app",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(output),
            "REPLACEMENT_SHA": replacement,
        },
    )
    assert git("rev-parse", "v1.8.3") == replacement
    assert f"commit={verified}" in output.read_text().splitlines()
    assert workflow["jobs"]["resolve"]["outputs"]["commit"] == "${{ steps.release.outputs.commit }}"
    for name in ("desktop", "android", "ios"):
        checkout = next(
            step
            for step in workflow["jobs"][name]["steps"]
            if step.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ needs.resolve.outputs.commit }}"


def test_desktop_smoke_packages_omit_debug_symbols_without_skipping_formats() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/apps.yml").read_text())
    job = workflow["jobs"]["desktop"]
    assert job["env"]["CARGO_PROFILE_DEV_DEBUG"] == "0"
    assert set(job["strategy"]["matrix"]["os"]) == {
        "macos-latest",
        "windows-latest",
        "ubuntu-latest",
    }
    packaging = next(
        step for step in job["steps"] if step.get("name") == "Build desktop installer packages"
    )
    assert "--debug --ci" in packaging["run"]
    assert "--bundles" not in packaging["run"]
    assert next(
        step for step in job["steps"] if step.get("name") == "Install and remove desktop packages"
    )


@pytest.mark.parametrize(
    ("private", "public", "allowed"),
    [("", "public", False), ("private", "", False), ("", "", False), ("private", "public", True)],
)
def test_release_requires_both_updater_keys_before_preparing_assets(
    tmp_path: Path, private: str, public: str, allowed: bool
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["desktop"]["steps"]
        if s.get("name") == "Prepare version and signing"
    )
    bash = shutil.which("bash")
    assert bash is not None
    binaries = tmp_path / "bin"
    binaries.mkdir()
    (tmp_path / "desktop").mkdir()
    marker = tmp_path / "prepared"
    for command in ("python3", "rustup", "bun"):
        script = binaries / command
        script.write_text(
            "#!/bin/sh\n"
            + ('printf prepared > "$PREPARED"\n' if command == "python3" else "")
            + "exit 0\n"
        )
        script.chmod(0o755)
    result = subprocess.run(
        [bash, "-c", step["run"]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={
            "PATH": str(binaries),
            "UPDATE_KEY": private,
            "UPDATE_PUBLIC_KEY": public,
            "TAG": "v1.31.1",
            "PREPARED": str(marker),
        },
    )
    assert (result.returncode == 0) is allowed, result.stderr
    assert marker.exists() is allowed


def test_macos_release_defaults_to_ad_hoc_without_disabling_updater_signatures() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    steps = workflow["jobs"]["desktop"]["steps"]
    gate = "vars.AGENTICOS_MACOS_SIGNING_ENABLED == 'true'"
    signing = next(
        step for step in steps if step.get("name") == "Require macOS signing and notarization"
    )
    assert signing["if"] == "runner.os == 'macOS' && " + gate
    action = next(step for step in steps if "uploadUpdaterJson" in step.get("with", {}))
    assert not any(name.startswith("APPLE_") for name in action["env"])
    assert signing["env"]["APPLE_CERTIFICATE"] == "${{ secrets.APPLE_CERTIFICATE }}"
    assert action["env"]["TAURI_SIGNING_PRIVATE_KEY"] == "${{ secrets.TAURI_SIGNING_PRIVATE_KEY }}"
    assert action["with"]["uploadUpdaterJson"] is False
    notice = next(
        step
        for step in steps
        if step.get("name") == "Sign macOS with the stable self-signed certificate"
    )
    assert notice["if"] == "runner.os == 'macOS' && vars.AGENTICOS_MACOS_SIGNING_ENABLED != 'true'"
    assert "Open Anyway" in notice["run"]


@pytest.mark.parametrize(
    "missing",
    [
        None,
        "APPLE_CERTIFICATE",
        "APPLE_CERTIFICATE_PASSWORD",
        "APPLE_SIGNING_IDENTITY",
        "APPLE_TEAM_ID",
        "APPLE_ID",
        "APPLE_PASSWORD",
    ],
)
def test_enabled_macos_signing_refuses_each_missing_credential(
    tmp_path: Path, missing: str | None
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["desktop"]["steps"]
        if s.get("name") == "Require macOS signing and notarization"
    )
    env = dict.fromkeys(step["env"], "test-credential")
    if missing is not None:
        env[missing] = ""
    bash = shutil.which("bash")
    assert bash is not None
    output = tmp_path / "github-env"
    result = subprocess.run(
        [bash, "-c", step["run"]],
        env={**env, "PATH": os.environ["PATH"], "GITHUB_ENV": str(output)},
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is (missing is None)
    assert "test-credential" not in result.stdout + result.stderr
    if missing is not None:
        assert missing in result.stdout
        assert not output.exists()
    else:
        exported = output.read_text()
        for name in env:
            assert name + "<<" in exported


def test_ad_hoc_macos_exports_only_the_ad_hoc_identity(tmp_path: Path) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["desktop"]["steps"]
        if s.get("name") == "Sign macOS with the stable self-signed certificate"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/macos_signing_identity.txt").write_text("# unpinned test distribution\n")
    output = tmp_path / "github-env"
    bash = shutil.which("bash")
    assert bash is not None
    subprocess.run(
        [bash, "-c", step["run"]],
        cwd=tmp_path,
        env={
            "GITHUB_ENV": str(output),
            "SIGNING_P12": "",
            "SIGNING_P12_PASSWORD": "",
            "SIGNING_IDENTITY": "",
        },
        check=True,
        capture_output=True,
    )
    assert output.read_text() == "APPLE_SIGNING_IDENTITY=-\n"


def test_self_signed_macos_needs_the_identity_name_before_touching_a_keychain(
    tmp_path: Path,
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["desktop"]["steps"]
        if s.get("name") == "Sign macOS with the stable self-signed certificate"
    )
    assert set(step["env"]) == {"SIGNING_P12", "SIGNING_P12_PASSWORD", "SIGNING_IDENTITY"}
    # The identity must prove it can sign before the build depends on it.
    assert step["run"].index("codesign --force --sign") < step["run"].index(
        "APPLE_SIGNING_IDENTITY=$SIGNING_IDENTITY"
    )
    output = tmp_path / "github-env"
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, "-c", step["run"]],
        env={
            "GITHUB_ENV": str(output),
            "PATH": os.environ["PATH"],
            "SIGNING_P12": "certificate",
            "SIGNING_P12_PASSWORD": "secret",
            "SIGNING_IDENTITY": "",
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert not output.exists()
    assert "secret" not in result.stdout + result.stderr


def test_release_bundler_receives_the_same_public_key_as_the_running_app(tmp_path: Path) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    steps = workflow["jobs"]["desktop"]["steps"]
    step = next(s for s in steps if s.get("name") == "Configure updater public key")
    action = next(s for s in steps if "uploadUpdaterJson" in s.get("with", {}))
    assert step["env"]["UPDATE_PUBLIC_KEY"] == action["env"]["AGENTICOS_UPDATER_PUBLIC_KEY"]
    path = tmp_path / "desktop/src-tauri/tauri.release.conf.json"
    path.parent.mkdir(parents=True)
    config = {
        "bundle": {"createUpdaterArtifacts": True},
        "plugins": {"updater": {"endpoints": ["https://example.test/latest.json"]}},
    }
    path.write_text(json.dumps(config))
    bash = shutil.which("bash")
    assert bash is not None
    subprocess.run(
        [bash, "-c", step["run"]],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"], "UPDATE_PUBLIC_KEY": "release-public-key"},
        check=True,
        capture_output=True,
    )
    expected = {
        **config,
        "plugins": {"updater": {**config["plugins"]["updater"], "pubkey": "release-public-key"}},
    }
    assert json.loads(path.read_text()) == expected
    assert config["bundle"]["createUpdaterArtifacts"] is True


@pytest.mark.parametrize("push_fails", [False, True])
def test_tap_deploy_key_is_scoped_and_removed_even_when_publishing_fails(
    tmp_path: Path,
    push_fails: bool,
) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["homebrew"]["steps"]
        if s.get("name") == "Publish the cask to the Homebrew tap"
    )
    assert step["env"].get("GH_META_TOKEN") == "${{ github.token }}"
    tools = tmp_path / "bin"
    tools.mkdir()
    git = tools / "git"
    git.write_text("""#!/bin/sh
case "$1" in
  clone)
    hosts=$(cat "$RUNNER_TEMP/tap_known_hosts")
    test "$hosts" = "github.com ssh-ed25519 public-host-key" || exit 1
    mkdir -p "$3" ;;
  diff) exit 1 ;;
  push) test "$PUSH_FAILS" = "false" ;;
esac
""")
    curl = tools / "curl"
    # Anonymous API access can be refused on a shared runner IP.
    curl.write_text("#!/bin/sh\nexit 22\n")
    gh = tools / "gh"
    gh.write_text("""#!/bin/sh
test "$1 $2" = "api meta" || exit 1
test "$GH_TOKEN" = "test-metadata-token" || exit 1
printf '%s\\n' 'github.com ssh-ed25519 public-host-key'
""")
    for tool in (git, curl, gh):
        tool.chmod(0o700)
    (tmp_path / "agenticos.rb").write_text("cask 'agenticos'\n")
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, "-c", step["run"]],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "TAP_DEPLOY_KEY": "test-private-deploy-key",
            "GH_TOKEN": "",
            "GH_META_TOKEN": "test-metadata-token",
            "TAG": "v1.35.0",
            "PUSH_FAILS": str(push_fails).lower(),
        },
    )
    assert (result.returncode != 0) == push_fails
    assert not (tmp_path / "tap_deploy_key").exists()
    assert not (tmp_path / "tap_known_hosts").exists()
    assert "test-private-deploy-key" not in result.stdout + result.stderr
    assert "test-metadata-token" not in result.stdout + result.stderr
    assert (tmp_path / "tap/Casks/agenticos.rb").read_text() == "cask 'agenticos'\n"


@pytest.mark.parametrize(
    "certificate", [b"trusted signing certificate", b"impostor certificate", None]
)
def test_installer_authenticates_certificate_bytes_not_designated_requirement(
    tmp_path: Path, certificate: bytes | None
) -> None:
    trusted = b"trusted signing certificate"
    pinned = "a619e028e78dfdff7635345c37bb4be891f5ac47"
    tools = tmp_path / "tools"
    tools.mkdir()
    codesign = tools / "codesign"
    codesign.write_text(
        "#!/bin/bash\n"
        'if [ "$1" = "--verify" ]; then exit 0; fi\n'
        'if [[ "$2" == --extract-certificates=* ]]; then\n'
        '  [ -f "$CERTIFICATE" ] || exit 1\n'
        '  prefix="${2#*=}"; cp "$CERTIFICATE" "${prefix}0"\n'
        "  exit 0\n"
        "fi\n"
        # A malicious signer can include the trusted pin in a requirement it authors.
        'echo "designated => identifier evil or certificate root = H\\"$pinned\\"" >&2\n'
    )
    codesign.chmod(0o755)
    cert = tmp_path / "certificate"
    if certificate is not None:
        cert.write_bytes(certificate)
    installer = (ROOT / "scripts/install_macos.sh").read_text()
    check = installer.split('if [ -n "$pinned" ]; then\n', 1)[1].split("\nelse\n", 1)[0]
    result = subprocess.run(
        ["/bin/bash", "-euo", "pipefail", "-c", check],
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "CERTIFICATE": str(cert),
            "pinned": pinned,
            "mount": str(tmp_path),
            "work": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is (certificate == trusted), result.stderr


def test_releases_only_read_dependency_caches_seeded_by_native_ci() -> None:
    release = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    apps = yaml.safe_load((ROOT / ".github/workflows/apps.yml").read_text())
    for name in ("desktop", "android", "ios"):
        steps = release["jobs"][name]["steps"]
        cache_steps = [step for step in steps if step.get("uses", "").startswith("actions/cache")]
        assert len(cache_steps) == 1
        restore = cache_steps[0]
        assert restore["uses"].startswith("actions/cache/restore@")
        seed = next(
            step
            for step in apps["jobs"][name]["steps"]
            if step.get("name") == "Cache Cargo downloads for CI and releases"
        )
        assert seed["uses"].startswith("actions/cache@")
        assert restore["with"] == seed["with"]
        assert "target" not in restore["with"]["path"]


@pytest.mark.parametrize("pin", ["351ec21dde69acfb29f5d2661b27c0f6a517035a", "", "malformed"])
def test_pinned_releases_refuse_missing_signing_material(tmp_path: Path, pin: str) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    step = next(
        s
        for s in workflow["jobs"]["desktop"]["steps"]
        if s.get("name") == "Sign macOS with the stable self-signed certificate"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/macos_signing_identity.txt").write_text("# Publisher pin\n" + pin + "\n")
    env_file = tmp_path / "github-env"
    env_file.touch()
    result = subprocess.run(
        ["/bin/bash", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "SIGNING_P12": "", "GITHUB_ENV": str(env_file)},
        capture_output=True,
        text=True,
    )
    assert (result.returncode != 0) is bool(pin)
    if pin:
        assert "MACOS_SELF_SIGNED_P12 is missing" in result.stdout
        assert env_file.read_text() == ""
    else:
        assert "APPLE_SIGNING_IDENTITY=-" in env_file.read_text()


@pytest.mark.parametrize("failure", [None, "signer", "signature", "certificate", "pin", "attach"])
def test_homebrew_authenticates_assets_before_publishing_checksums(
    tmp_path: Path, failure: str | None
) -> None:
    trusted = b"trusted publisher certificate"
    cert = tmp_path / "certificate"
    cert.write_bytes(b"impostor" if failure == "signer" else trusted)
    pin = tmp_path / "pin"
    pin.write_text("malformed" if failure == "pin" else "114d1d66465f9e2174313defbbeb59639eafeeef")
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "hdiutil").write_text("""#!/bin/bash
if [ "$1" = attach ]; then
  [ "$FAILURE" != attach ] || exit 1
  mkdir -p "$4/AgenticOS.app"
else
  printf '%s' "$2" > "$DETACHED"
fi
""")
    (tools / "codesign").write_text("""#!/bin/bash
if [ "$1" = --verify ]; then
  [ "$FAILURE" != signature ]
else
  [ "$FAILURE" != certificate ] || exit 1
  cp "$CERTIFICATE" "${2#*=}0"
fi
""")
    for tool in tools.iterdir():
        tool.chmod(0o700)
    detached = tmp_path / "detached"
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, str(ROOT / "scripts/verify_macos_dmg.sh"), "asset.dmg", str(pin)],
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "FAILURE": failure or "",
            "CERTIFICATE": str(cert),
            "DETACHED": str(detached),
        },
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is (failure is None), result.stderr
    if failure == "pin":
        assert not detached.exists()
    else:
        mount = Path(detached.read_text())
        assert not mount.parent.exists()

    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    job = workflow["jobs"]["homebrew"]
    assert job["runs-on"] == "macos-latest"
    attach = next(
        s for s in job["steps"] if s.get("name") == "Attach the cask for both Mac architectures"
    )
    commands = attach["run"]
    assert commands.index("verify_macos_dmg.sh") < commands.index("homebrew_cask.py")
    assert 'for dmg in "$RUNNER_TEMP"/dmgs/*.dmg' in commands


def test_downloads_publish_version_free_installer_names(tmp_path: Path) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    job = workflow["jobs"]["downloads"]
    assert set(job["needs"]) == {"resolve", "desktop"}
    tools = tmp_path / "tools"
    tools.mkdir()
    uploaded = tmp_path / "uploaded"
    (tools / "gh").write_text(f"""#!/bin/bash
set -euo pipefail
if [ "$1 $2" = "release download" ]; then
  printf '%s' "$5" > "$7/$5"
elif [ "$1 $2" = "release upload" ]; then
  shift 3
  for file in "$@"; do [ "$file" = --clobber ] || echo "$(basename "$file")=$(cat "$file")"; done > {uploaded}
fi
""")
    (tools / "gh").chmod(0o755)
    runner = tmp_path / "runner"
    runner.mkdir()
    result = subprocess.run(
        ["/bin/bash", "-c", job["steps"][0]["run"]],
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "TAG": "v1.117.0",
            "RUNNER_TEMP": str(runner),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    # Each stable name carries the bytes of this release's versioned installer.
    assert sorted(uploaded.read_text().split()) == sorted(
        [
            "AgenticOS_aarch64.dmg=AgenticOS_1.117.0_aarch64.dmg",
            "AgenticOS_x64.dmg=AgenticOS_1.117.0_x64.dmg",
            "AgenticOS_x64-setup.exe=AgenticOS_1.117.0_x64-setup.exe",
            "AgenticOS_x64_en-US.msi=AgenticOS_1.117.0_x64_en-US.msi",
            "AgenticOS_amd64.deb=AgenticOS_1.117.0_amd64.deb",
            "AgenticOS.x86_64.rpm=AgenticOS-1.117.0-1.x86_64.rpm",
            "AgenticOS_amd64.AppImage=AgenticOS_1.117.0_amd64.AppImage",
        ]
    )
    homebrew = next(
        s
        for s in workflow["jobs"]["homebrew"]["steps"]
        if s.get("name") == "Attach the cask for both Mac architectures"
    )
    assert '--pattern "AgenticOS_${TAG#v}_*.dmg"' in homebrew["run"]


def _notarize_dmg(
    tmp_path: Path, status: str, images: int = 1
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/app-release.yml").read_text())
    steps = workflow["jobs"]["desktop"]["steps"]
    step = next(s for s in steps if s.get("name") == "Notarize and staple the macOS disk image")
    # It replaces the asset tauri-action uploaded, so it must run after it.
    assert steps.index(step) > next(
        i for i, s in enumerate(steps) if s.get("uses", "").startswith("tauri-apps/tauri-action@")
    )
    assert "AGENTICOS_MACOS_SIGNING_ENABLED == 'true'" in step["if"]
    work = tmp_path / "work"
    bundle = work / "desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg"
    bundle.mkdir(parents=True)
    for index in range(images):
        (bundle / f"AgenticOS_1.120.0_aarch64{'-extra' * index}.dmg").write_text("image")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls"
    for name, body in {
        "xcrun": f"""echo "xcrun $1 $2 $3" >> {calls}
if [ "$1 $2" = "notarytool submit" ]; then echo '{{"id":"sub-1","status":"{status}"}}'; fi""",
        "spctl": f'echo "spctl $*" >> {calls}',
        "gh": f'echo "gh $1 $2 $3 $(basename "$4") $5" >> {calls}',
    }.items():
        (tools / name).write_text(f"#!/bin/bash\nset -euo pipefail\n{body}\n")
        (tools / name).chmod(0o755)
    env = {
        "PATH": f"{tools}:{os.environ['PATH']}",
        "TAG": "v1.120.0",
        "TARGET": "aarch64-apple-darwin",
        "APPLE_ID": "dev@example.com",
        "APPLE_PASSWORD": "app-specific-secret",
        "APPLE_TEAM_ID": "TEAM123456",
    }
    result = subprocess.run(
        ["/bin/bash", "-c", step["run"]], cwd=work, env=env, capture_output=True, text=True
    )
    return result, calls.read_text().splitlines() if calls.exists() else []


def test_the_macos_disk_image_is_notarized_stapled_and_replaced(tmp_path: Path) -> None:
    result, calls = _notarize_dmg(tmp_path, "Accepted")

    assert result.returncode == 0, result.stderr
    image = "desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/AgenticOS_1.120.0_aarch64.dmg"
    assert calls == [
        f"xcrun notarytool submit {image}",
        f"xcrun stapler staple {image}",
        f"spctl --assess --type open --context context:primary-signature -vv {image}",
        "gh release upload v1.120.0 AgenticOS_1.120.0_aarch64.dmg --clobber",
    ]
    assert "app-specific-secret" not in result.stdout + result.stderr


def test_a_refused_notarization_keeps_the_release_asset_and_prints_apple_log(
    tmp_path: Path,
) -> None:
    result, calls = _notarize_dmg(tmp_path, "Invalid")

    assert result.returncode == 1
    assert "notarization of AgenticOS_1.120.0_aarch64.dmg ended Invalid" in result.stdout
    assert calls[-1] == "xcrun notarytool log sub-1"
    assert not any(call.startswith(("gh ", "xcrun stapler")) for call in calls)


def test_disk_image_notarization_refuses_an_ambiguous_bundle(tmp_path: Path) -> None:
    result, calls = _notarize_dmg(tmp_path, "Accepted", images=2)

    assert result.returncode == 1
    assert "Expected one disk image for aarch64-apple-darwin, found 2" in result.stdout
    assert calls == []
