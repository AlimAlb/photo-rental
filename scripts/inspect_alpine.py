"""Cross-check the tested Alpine image SBOM against the distro's public secfixes."""

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from univers.versions import AlpineLinuxVersion


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sbom", type=Path)
    parser.add_argument("image_metadata", type=Path)
    parser.add_argument("secdb_directory", type=Path)
    args = parser.parse_args()
    sbom = args.sbom.read_bytes()
    components = json.loads(sbom)["components"]
    os_version = next(item["version"] for item in components if item["type"] == "operating-system" and item["name"] == "alpine")
    distro = "v" + ".".join(os_version.split(".")[:2])
    packages = defaultdict(set)
    virtual = []
    for item in components:
        if not item.get("purl", "").startswith("pkg:apk/"):
            continue
        props = {prop["name"].rsplit(":", 1)[-1]: prop["value"] for prop in item["properties"]}
        if item["name"].startswith(".") and "SrcName" not in props:
            virtual.append(item["name"])
            continue
        packages[(props["SrcName"], props["SrcVersion"])].add(item["name"])

    fixes = defaultdict(dict)
    sources = []
    for repo in ("main", "community"):
        raw = (args.secdb_directory / f"alpine-{repo}.json").read_bytes()
        source = json.loads(raw)
        if source["distroversion"] != distro or source["reponame"] != repo:
            raise ValueError(f"Unexpected secdb source {repo}")
        sources.append({"url": f"https://secdb.alpinelinux.org/{distro}/{repo}.json", "sha256": hashlib.sha256(raw).hexdigest()})
        for entry in source["packages"]:
            package = entry["pkg"]
            for fixed, advisories in package["secfixes"].items():
                for advisory in advisories:
                    previous = fixes[package["name"]].get(advisory)
                    if previous is None or AlpineLinuxVersion(fixed) < AlpineLinuxVersion(previous):
                        fixes[package["name"]][advisory] = fixed

    results = []
    for (name, installed), binaries in sorted(packages.items()):
        secfixes = fixes.get(name, {})
        matches = [
            {"id": advisory, "fixed": fixed}
            for advisory, fixed in sorted(secfixes.items())
            if AlpineLinuxVersion(installed) < AlpineLinuxVersion(fixed)
        ]
        results.append({
            "source_package": name,
            "installed": installed,
            "binary_packages": sorted(binaries),
            "secdb_entries": len(secfixes),
            "possible_unfixed_advisories": matches,
        })

    print(json.dumps({
        "method": "compare exact Alpine source versions from the verified image CycloneDX to published secfixes",
        "limitations": "fixed advisories in Alpine SecDB only; matches require applicability triage",
        "comparison_library": f"univers {version('univers')}",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "image": args.image_metadata.read_text().split()[0],
        "sbom_sha256": hashlib.sha256(sbom).hexdigest(),
        "sources": sources,
        "virtual_packages_without_source": sorted(virtual),
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
