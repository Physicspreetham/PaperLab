import os
from pathlib import Path
import subprocess
import sys


def test_worker_overrides_windows_legacy_log_encoding():
    root = Path(__file__).resolve().parents[2]
    script = (
        "import sys; sys.path.insert(0, 'importer_EJEE'); "
        "from web_worker import configure_output; configure_output(); "
        "print('classification: ' + chr(0x2192) + ' ' + chr(0x03b8) + ' ' + chr(0x2713)); "
        "print('error: ' + chr(0x2192), file=sys.stderr)"
    )
    result = subprocess.run([sys.executable, '-c', script], cwd=root,
                            env={**os.environ, 'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'},
                            capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode('utf-8', errors='replace')
    assert 'classification: → θ ✓' in result.stdout.decode('utf-8')
    assert 'error: →' in result.stderr.decode('utf-8')
