#!/usr/bin/env python3
"""Stage public GHCR images through the Mac host network and load them into Docker."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


REGISTRY = "ghcr.io"
IMAGE_NAMES = (
    "angrygabbar/sourcepoint-stockai",
)
MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
SUPPORTED_LAYER_TYPES = {
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.v1.tar+gzip",
    "application/vnd.docker.image.rootfs.diff.tar",
    "application/vnd.docker.image.rootfs.diff.tar.gzip",
}


class StagingError(Exception):
    """An image staging error with no credentials or signed URLs in its message."""


def registry_token(error: urllib.error.HTTPError, repository: str) -> str:
    challenge = error.headers.get("WWW-Authenticate", "")
    params = dict(re.findall(r'(\w+)="([^"]+)"', challenge))
    realm = params.get("realm")
    if not realm:
        raise StagingError("GHCR did not provide an anonymous pull challenge.")

    token_url = realm + "?" + urllib.parse.urlencode(
        {
            "service": params.get("service", REGISTRY),
            "scope": params.get("scope", f"repository:{repository}:pull"),
        }
    )
    try:
        with urllib.request.urlopen(token_url, timeout=30) as response:
            payload = json.load(response)
    except Exception as exc:
        raise StagingError(f"Could not obtain a public pull token ({type(exc).__name__}).") from None

    token = payload.get("token") or payload.get("access_token")
    if not token:
        raise StagingError("GHCR returned an empty public pull token.")
    return token


def fetch_json(url: str, repository: str, token: str | None = None) -> tuple[bytes, dict[str, Any], str | None]:
    headers = {"Accept": MANIFEST_ACCEPT}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            raw = response.read()
            return raw, json.loads(raw), token
    except urllib.error.HTTPError as error:
        if error.code != 401 or token:
            raise StagingError(f"GHCR manifest request failed with HTTP {error.code}.") from None
        token = registry_token(error, repository)
        headers["Authorization"] = f"Bearer {token}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
                raw = response.read()
                return raw, json.loads(raw), token
        except Exception as exc:
            raise StagingError(f"GHCR manifest request failed ({type(exc).__name__}).") from None
    except Exception as exc:
        raise StagingError(f"GHCR manifest request failed ({type(exc).__name__}).") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request: Any, response: Any, code: int, message: str, headers: Any, new_url: str) -> None:
        return None


def open_blob(url: str, repository: str, token: str | None) -> tuple[Any, str | None]:
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in range(2):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            response = opener.open(urllib.request.Request(url, headers=headers), timeout=120)
            return response, token
        except urllib.error.HTTPError as error:
            if error.code == 401 and attempt == 0:
                token = registry_token(error, repository)
                continue
            if error.code not in (301, 302, 307, 308):
                raise StagingError(f"GHCR image layer request failed with HTTP {error.code}.") from None
            location = error.headers.get("Location")
            if not location or urllib.parse.urlparse(location).scheme != "https":
                raise StagingError("GHCR returned an invalid image-layer redirect.") from None
            try:
                # The redirect is a signed URL; never forward GHCR authorization to it.
                return urllib.request.urlopen(urllib.request.Request(location), timeout=120), token
            except Exception as exc:
                raise StagingError(f"GHCR image layer download failed ({type(exc).__name__}).") from None
        except Exception as exc:
            raise StagingError(f"GHCR image layer request failed ({type(exc).__name__}).") from None
    raise StagingError("GHCR image layer authorization failed.")


def digest_hex(value: str) -> str:
    algorithm, separator, digest = value.partition(":")
    if not separator or algorithm != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise StagingError("GHCR returned an invalid SHA-256 digest.")
    return digest


def download_blob(
    repository: str,
    digest: str,
    target: Path,
    token: str | None,
) -> tuple[str | None, int]:
    expected = digest_hex(digest)
    if target.exists():
        checksum = hashlib.sha256()
        with target.open("rb") as existing:
            for chunk in iter(lambda: existing.read(1024 * 1024), b""):
                checksum.update(chunk)
        if checksum.hexdigest() != expected:
            raise StagingError("A staged image blob failed its SHA-256 check.")
        return token, target.stat().st_size

    response, token = open_blob(f"https://{REGISTRY}/v2/{repository}/blobs/{digest}", repository, token)
    checksum = hashlib.sha256()
    size = 0
    try:
        with response, target.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                checksum.update(chunk)
                size += len(chunk)
                output.write(chunk)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise StagingError(f"Image layer download failed ({type(exc).__name__}).") from None

    if checksum.hexdigest() != expected:
        target.unlink(missing_ok=True)
        raise StagingError("A downloaded image blob failed its SHA-256 check.")
    return token, size


def load_image_manifest(
    repository: str,
    tag: str,
    blob_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    reference = f"{REGISTRY}/{repository}:{tag}"
    manifest_url = f"https://{REGISTRY}/v2/{repository}/manifests/{tag}"
    raw, manifest, token = fetch_json(manifest_url, repository)

    if "manifests" in manifest:
        matches = [
            descriptor
            for descriptor in manifest["manifests"]
            if descriptor.get("platform", {}).get("os") == "linux"
            and descriptor.get("platform", {}).get("architecture") == "arm64"
        ]
        if len(matches) != 1:
            raise StagingError(f"Expected one linux/arm64 image manifest for {reference}.")
        descriptor = matches[0]
        raw, manifest, token = fetch_json(
            f"https://{REGISTRY}/v2/{repository}/manifests/{descriptor['digest']}", repository, token
        )
        if hashlib.sha256(raw).hexdigest() != digest_hex(descriptor["digest"]):
            raise StagingError(f"The platform manifest digest did not match for {reference}.")

    config_descriptor = manifest.get("config", {})
    config_digest = config_descriptor.get("digest", "")
    config_path = blob_dir / digest_hex(config_digest)
    token, config_size = download_blob(repository, config_digest, config_path, token)
    config = json.loads(config_path.read_bytes())
    if config.get("os") != "linux" or config.get("architecture") != "arm64":
        raise StagingError(f"The published image architecture is not linux/arm64: {reference}.")

    manifest_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    manifest_size = len(raw)
    manifest_path = blob_dir / digest_hex(manifest_digest)
    manifest_path.write_bytes(raw)

    layer_sources: dict[str, dict[str, Any]] = {}
    layer_paths: list[str] = []
    total_layer_size = 0
    for layer in manifest.get("layers", []):
        media_type = layer.get("mediaType", "")
        if media_type not in SUPPORTED_LAYER_TYPES:
            raise StagingError(f"Unsupported layer compression in {reference}.")
        digest = layer.get("digest", "")
        path = blob_dir / digest_hex(digest)
        token, size = download_blob(repository, digest, path, token)
        total_layer_size += size
        layer_paths.append(f"blobs/sha256/{digest_hex(digest)}")
        layer_sources[digest] = {"mediaType": media_type, "size": size, "digest": digest}

    descriptor = {
        "mediaType": manifest.get("mediaType", "application/vnd.oci.image.manifest.v1+json"),
        "digest": manifest_digest,
        "size": manifest_size,
        "annotations": {
            "org.opencontainers.image.ref.name": reference,
            "io.containerd.image.name": reference,
        },
    }
    docker_manifest = {
        "Config": f"blobs/sha256/{digest_hex(config_digest)}",
        "RepoTags": [reference],
        "Layers": layer_paths,
        "LayerSources": layer_sources,
    }
    print(
        f"Staged {reference}: {len(layer_paths)} layers, "
        f"{(total_layer_size + config_size) / (1024 * 1024):.1f} MiB."
    )
    return descriptor, docker_manifest


def add_bytes(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o644
    info.mtime = 0
    archive.addfile(info, io.BytesIO(data))


def run() -> None:
    tag = os.environ.get("IMAGE_TAG", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", tag):
        raise StagingError("IMAGE_TAG is missing or invalid.")

    references = [f"{REGISTRY}/{repository}:{tag}" for repository in IMAGE_NAMES]
    if all(
        subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", reference],
            capture_output=True,
            text=True,
        ).stdout.strip()
        == "linux/arm64"
        for reference in references
    ):
        print(f"All {len(references)} production images are already loaded for linux/arm64.")
        return

    runner_temp = os.environ.get("RUNNER_TEMP")
    temp_parent = Path(runner_temp) if runner_temp else None
    if temp_parent and not temp_parent.is_dir():
        raise StagingError("The runner temporary directory is unavailable.")

    with tempfile.TemporaryDirectory(prefix="institute-image-stage-", dir=temp_parent) as temp_name:
        root = Path(temp_name)
        blob_dir = root / "blobs" / "sha256"
        blob_dir.mkdir(parents=True)
        descriptors: list[dict[str, Any]] = []
        docker_manifests: list[dict[str, Any]] = []
        for repository in IMAGE_NAMES:
            descriptor, docker_manifest = load_image_manifest(repository, tag, blob_dir)
            descriptors.append(descriptor)
            docker_manifests.append(docker_manifest)

        index = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": descriptors}
        docker_manifest_data = json.dumps(docker_manifests, separators=(",", ":")).encode()
        archive_path = root / "institute-images.tar"
        with tarfile.open(archive_path, mode="w") as archive:
            add_bytes(archive, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
            add_bytes(archive, "index.json", json.dumps(index, separators=(",", ":")).encode())
            add_bytes(archive, "manifest.json", docker_manifest_data)
            for path in sorted(blob_dir.iterdir()):
                info = tarfile.TarInfo(f"blobs/sha256/{path.name}")
                info.size = path.stat().st_size
                info.mode = 0o644
                info.mtime = 0
                with path.open("rb") as source:
                    archive.addfile(info, source)

        print("Loading verified image archives into the Mac mini Docker engine.")
        subprocess.run(["docker", "load", "--input", str(archive_path)], check=True)
        for repository in IMAGE_NAMES:
            reference = f"{REGISTRY}/{repository}:{tag}"
            architecture = subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", reference],
                text=True,
            ).strip()
            if architecture != "linux/arm64":
                raise StagingError(f"Docker loaded an unexpected architecture for {reference}.")
        print(f"All {len(IMAGE_NAMES)} production images are locally loaded and verified for linux/arm64.")


if __name__ == "__main__":
    try:
        run()
    except StagingError as error:
        print(f"Image staging failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:
        print(f"Image staging failed ({type(error).__name__}); details were suppressed to protect credentials.", file=sys.stderr)
        raise SystemExit(1) from None
