"""Use the packaged Excel reader ahead of sources or installed dependencies."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'excel_reader.zip'


def configure_excel_reader():
    # The development tree has unpacked sources. Release ZIPs ship only the
    # dependency archive, which avoids per-file extraction and stale bytecode.
    dependency = ARCHIVE if ARCHIVE.is_file() else ROOT / 'vendor'
    sys.path.insert(0, str(dependency))
