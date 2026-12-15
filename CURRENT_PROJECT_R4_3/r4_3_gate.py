"""Verify the pinned R4.2 Development archive without network or Held-out access."""
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from r4_core import require

BASE = Path(__file__).resolve().parent.parent
R42_ARCHIVE = BASE / "R4_2_DEV_EVIDENCE.zip"
R42_ARCHIVE_SHA256 = "338b4f4e6d7a2539728a0c3b679f3d6cbcabda3b6bf30b53ba44c6600cfdf4ab"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_r42_archive(archive: Path | None = None) -> dict:
    archive = (archive or R42_ARCHIVE).resolve()
    require(archive.is_file(), "Pinned R4.2 Development evidence archive is missing")
    archive_hash = sha(archive)
    require(archive_hash == R42_ARCHIVE_SHA256, "R4.2 Development archive hash mismatch")

    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        require(zf.testzip() is None, "R4.2 archive CRC failure")
        require(names and all(not PurePosixPath(n).is_absolute()
                              and ".." not in PurePosixPath(n).parts for n in names),
                "Unsafe path in R4.2 archive")
        roots = {PurePosixPath(n).parts[0] for n in names if PurePosixPath(n).parts}
        require(roots == {"Team98_R4_2"}, "Unexpected R4.2 archive layout")
        manifest_name = "Team98_R4_2/PACKAGE.sha256"
        require(manifest_name in names, "R4.2 package manifest missing")
        manifest = zf.read(manifest_name).decode("utf-8").splitlines()
        expected = {}
        for line in manifest:
            require(len(line) > 66 and line[64:66] == "  ", "Malformed R4.2 package manifest")
            expected[line[66:]] = line[:64]
        actual_names = {n[len("Team98_R4_2/"):] for n in names
                        if n.startswith("Team98_R4_2/") and n != manifest_name and not n.endswith("/")}
        require(set(expected) == actual_names, "R4.2 package manifest inventory mismatch")
        for rel, digest in expected.items():
            require(hashlib.sha256(zf.read("Team98_R4_2/" + rel)).hexdigest() == digest,
                    "R4.2 package file hash mismatch: " + rel)
        with tempfile.TemporaryDirectory(prefix="team98_r42_verify_") as td:
            zf.extractall(td)
            package_root = Path(td) / "Team98_R4_2"
            child = Path(__file__).with_name("verify_r42_child.py")
            proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(child),
                                   "--package-root", str(package_root)],
                                  cwd=package_root, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=180)
            if proc.returncode != 0:
                detail = (proc.stdout + "\n" + proc.stderr)[-5000:]
                raise ValueError("R4.2 independent replay failed: " + detail)
            lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
            require(bool(lines), "R4.2 verifier returned no JSON evidence")
            result = json.loads(lines[-1])
    result["archive_sha256"] = archive_hash
    require(result.get("status") == "VERIFIED_R4_2_DEVELOPMENT"
            and result.get("decisions") == 48 and result.get("heldout_accessed") is False,
            "R4.2 Development gate did not pass")
    return result
