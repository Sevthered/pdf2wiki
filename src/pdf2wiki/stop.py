# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stop of a run by a signal: SIGTERM or SIGHUP while a MinerU pass runs.

It lives here, apart from the converter, so that `cli.main` can catch it without importing the
converter (and PyMuPDF) for every command.
"""

from __future__ import annotations

import contextlib
import os
import signal


class Stopped(BaseException):
    """SIGTERM or SIGHUP while a pass runs (the remote `timeout`, a lost ssh session).

    A BaseException, as KeyboardInterrupt is: a stop must not be taken for one book's failure by
    an `except Exception`, so a batch stops too. `cli.main` ends the process by the same signal.
    """

    def __init__(self, signum: int) -> None:
        super().__init__(signum)  # the only argument: a copy or a pickle rebuilds it the same
        self.signum = signum

    def __str__(self) -> str:
        return f"signal {self.signum} ({signal_name(self.signum)})"


def die_by(signum: int) -> int:
    """End the process by `signum` itself, as Python does for an uncaught KeyboardInterrupt.

    An exit code of 128 + `signum` looks the same in `$?`, but it is not the same to a shell: bash
    stops a loop on Ctrl-C only when the child died by SIGINT. A child that exits 130 has, for bash,
    handled the Ctrl-C, and the loop goes on to the next book. Returns 128 + `signum` if the
    process is still alive (a platform with no such signal).
    """
    with contextlib.suppress(OSError, ValueError):
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
    return 128 + signum


def signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return "unknown"
