import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from hevy_intervals_sync.privileges import PrivilegeError, _id, drop_privileges

ROOT = Path(__file__).resolve().parents[1]
needs_root = pytest.mark.skipif(os.name != "posix" or os.geteuid() != 0, reason="needs root")


def test_ids_default_and_validate():
    assert _id({}, "PUID") == 1000
    assert _id({"PUID": "99"}, "PUID") == 99
    with pytest.raises(PrivilegeError):
        _id({"PUID": "nobody"}, "PUID")


@pytest.mark.skipif(os.name == "posix" and os.geteuid() == 0, reason="runs as non-root")
def test_noop_when_not_root(tmp_path):
    drop_privileges(tmp_path / "data", {"PUID": "99", "PGID": "100"})
    assert not (tmp_path / "data").exists()


@needs_root
def test_root_hands_data_to_puid_and_drops():
    # pytest's tmp_path sits under a root-only directory, so use a traversable one
    base = Path(tempfile.mkdtemp(dir="/tmp"))
    os.chmod(base, 0o755)
    data = base / "data"
    data.mkdir()
    (data / "state.db").write_text("x")
    code = (
        "import os, pathlib;"
        "from hevy_intervals_sync.privileges import drop_privileges;"
        f"drop_privileges(pathlib.Path({str(data)!r}), {{'PUID': '99', 'PGID': '100'}});"
        f"open({str(data / 'new')!r}, 'w').write('ok');"
        "print(os.getuid(), os.getgid(), os.getgroups())"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout.split(maxsplit=2)
    assert out[:2] == ["99", "100"] and out[2].strip() == "[]"
    for p in (data, data / "state.db", data / "new"):
        st = p.stat()
        assert (st.st_uid, st.st_gid) == (99, 100)
    shutil.rmtree(base)
