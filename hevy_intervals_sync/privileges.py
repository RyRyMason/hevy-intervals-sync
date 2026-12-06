"""Run as PUID/PGID, the way most self-hosted images do.

When started as root (the image default), the data directory is handed to
PUID:PGID and the process drops to that user before doing anything else.
This also covers `docker exec` sessions, which start as root and bypass the
entrypoint. If the container is already started as a non-root user
(`--user`), nothing changes.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Mapping

log = logging.getLogger(__name__)


class PrivilegeError(RuntimeError):
    pass


def _id(env: Mapping[str, str], name: str) -> int:
    raw = env.get(name, "1000").strip() or "1000"
    if not raw.isdigit():
        raise PrivilegeError(f"{name} must be a number, got {raw!r}")
    return int(raw)


def drop_privileges(data_dir: Path, env: Mapping[str, str] | None = None) -> None:
    if os.name != "posix" or os.geteuid() != 0:
        return
    env = os.environ if env is None else env
    puid, pgid = _id(env, "PUID"), _id(env, "PGID")
    if puid == 0:
        log.warning("PUID=0: running as root")
        return

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        for path in (data_dir, *data_dir.rglob("*")):
            st = path.lstat()
            if (st.st_uid, st.st_gid) != (puid, pgid):
                os.lchown(path, puid, pgid)
    except OSError as exc:  # e.g. root-squashed network share
        log.warning("Could not set ownership of %s to %d:%d (%s)", data_dir, puid, pgid, exc)

    os.setgroups([])
    os.setgid(pgid)
    os.setuid(puid)
