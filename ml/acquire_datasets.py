"""Acquire large, documented public datasets for VitalWatch research.

Examples:
  python ml/acquire_datasets.py --datasets mitbih,wearable_stress,nhanes
  python ml/acquire_datasets.py --datasets ptbxl

PTB-XL requires about 5 GB free after extraction. MIMIC-IV and Kaggle data are
intentionally not fetched here: MIMIC requires a signed data-use agreement and
Kaggle requires the account holder's API credentials and acceptance of terms.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "datasets" / "raw"

# These are the official PhysioNet ZIP endpoints. Their files are open-access,
# but the source licence and citation still apply.
ARCHIVES = {
    "ptbxl": {
        "url": "https://physionet.org/content/ptb-xl/get-zip/1.0.3/",
        "filename": "ptb-xl-1.0.3.zip",
        "estimated_extract_bytes": 3_000_000_000,
        "description": "ECG: PTB-XL, 21,837 annotated 12-lead ECGs",
    },
    "ptbxl_plus": {
        "url": "https://physionet.org/content/ptb-xl-plus/get-zip/1.0.1/",
        "filename": "ptb-xl-plus-1.0.1.zip",
        "estimated_extract_bytes": 2_000_000_000,
        "description": "ECG: PTB-XL+ companion features for the PTB-XL records",
    },
    "mitbih": {
        "url": "https://physionet.org/content/mitdb/get-zip/1.0.0/",
        "filename": "mit-bih-1.0.0.zip",
        "estimated_extract_bytes": 110_000_000,
        "description": "ECG: MIT-BIH Arrhythmia Database",
    },
    "wearable_stress": {
        "url": "https://physionet.org/content/wearable-device-dataset/get-zip/1.0.1/",
        "filename": "wearable-stress-1.0.1.zip",
        "estimated_extract_bytes": 250_000_000,
        "description": "Stress/activity: BVP, motion, skin temperature and EDA",
    },
}

# Public NHANES XPT components. Each cycle is merged only by a downstream,
# documented cohort-building script; never concatenate people across cycles
# without retaining the survey cycle and sampling weights.
NHANES_CYCLES = {
    # CDC's current data host uses the first year of each survey cycle.
    "2011-2012": ("G", "2011", False), "2013-2014": ("H", "2013", False),
    "2015-2016": ("I", "2015", False), "2017-2018": ("J", "2017", False),
}
NHANES_COMPONENTS = ("DEMO", "BMX", "BPX", "BPQ", "DIQ", "MCQ", "GLU", "TCHOL", "HDL")


def download(url: str, destination: Path, expected_prefix: bytes | None = None, retries: int = 4) -> None:
    """Download an archive safely, retaining a partial file after interruption.

    PhysioNet supports HTTP range requests, so a later invocation continues a
    partial archive rather than re-downloading a multi-gigabyte file.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0:
        if expected_prefix is None or destination.read_bytes()[:len(expected_prefix)] == expected_prefix:
            print(f"Already downloaded: {destination}")
            return
        print(f"Replacing invalid download: {destination}")
        destination.unlink()
    temporary = destination.with_suffix(destination.suffix + ".part")
    offset = temporary.stat().st_size if temporary.exists() else 0
    for attempt in range(1, retries + 1):
        headers = {"User-Agent": "VitalWatch dataset downloader/1.0"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            print(f"{'Resuming' if offset else 'Downloading'} {url}\n  -> {destination}")
            with urllib.request.urlopen(request, timeout=60) as response:
                # A server that ignores Range returns 200; restart rather than
                # appending a full archive to the partial archive.
                append = offset > 0 and getattr(response, "status", None) == 206
                if offset and not append:
                    print("Server did not accept resume request; restarting this file.")
                    offset = 0
                with temporary.open("ab" if append else "wb") as output:
                    shutil.copyfileobj(response, output, length=1024 * 1024)
            break
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if attempt == retries:
                raise RuntimeError(
                    f"Could not download {url} after {retries} attempts. "
                    "Your partial .part file was kept; check your DNS/internet connection and rerun the same command."
                ) from error
            delay = attempt * 3
            print(f"Network error ({error}); retrying in {delay} seconds ({attempt}/{retries}).")
            time.sleep(delay)
            offset = temporary.stat().st_size if temporary.exists() else 0
    if expected_prefix is not None and temporary.read_bytes()[:len(expected_prefix)] != expected_prefix:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(f"Download from {url} was not the expected data file; it was not saved.")
    temporary.replace(destination)


def extract(archive: Path, destination: Path) -> None:
    marker = destination / ".extracted"
    if marker.exists():
        print(f"Already extracted: {destination}")
        return
    print(f"Extracting {archive.name} -> {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        source.extractall(destination)
    marker.write_text("Extraction completed by ml/acquire_datasets.py\n")


def acquire_archive(name: str) -> None:
    spec = ARCHIVES[name]
    target = RAW / name
    free = shutil.disk_usage(RAW.parent).free
    required = spec["estimated_extract_bytes"] * 2
    if free < required:
        raise RuntimeError(f"Insufficient free disk space for {name}. Need about {required / 1e9:.1f} GB free.")
    print(f"\n{name}: {spec['description']}")
    archive = RAW / "archives" / spec["filename"]
    download(spec["url"], archive)
    extract(archive, target)


def acquire_nhanes() -> None:
    print("\nnhanes: public multi-cycle examination, laboratory and questionnaire files")
    for cycle, (suffix, source_year, prefix_suffix) in NHANES_CYCLES.items():
        for component in NHANES_COMPONENTS:
            filename = f"{suffix}_{component}.XPT" if prefix_suffix else f"{component}_{suffix}.XPT"
            url = f"https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/{source_year}/DataFiles/{filename}"
            download(url, RAW / "nhanes" / cycle / filename, expected_prefix=b"HEADER RECORD*******LIBRARY")


parser = argparse.ArgumentParser()
parser.add_argument("--datasets", default="mitbih,wearable_stress,nhanes",
                    help="Comma-separated: ptbxl,ptbxl_plus,mitbih,wearable_stress,nhanes,all")
args = parser.parse_args()
requested = set(part.strip().lower() for part in args.datasets.split(",") if part.strip())
if "all" in requested:
    # PTB-XL+ is an optional 2 GB feature companion, not part of the normal download.
    requested = {"ptbxl", "mitbih", "wearable_stress", "nhanes"}
unknown = requested - set(ARCHIVES) - {"nhanes"}
if unknown:
    sys.exit(f"Unknown dataset(s): {', '.join(sorted(unknown))}")

for dataset in ("ptbxl", "ptbxl_plus", "mitbih", "wearable_stress"):
    if dataset in requested:
        acquire_archive(dataset)
if "nhanes" in requested:
    acquire_nhanes()
print("\nAcquisition complete. Review each dataset's licence, citation and model-card requirements before training.")
