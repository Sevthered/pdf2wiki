# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stop of a run by a signal: SIGTERM or SIGHUP while a MinerU pass runs.

It lives here, apart from the converter, so that `cli.main` can catch it without importing the
converter (and PyMuPDF) for every command.
"""

from __future__ import annotations

import signal


class Stopped(BaseException):
    """SIGTERM or SIGHUP while a pass runs (the remote `timeout`, a lost ssh session).

    A BaseException, as KeyboardInterrupt is: a stop must not be taken for one book's failure by
    an `except Exception`, so a batch stops too. `cli.main` turns it into exit 128 + `signum`.
    """

    def __init__(self, signum: int) -> None:
        super().__init__(f"signal {signum} ({signal_name(signum)})")
        self.signum = signum


def signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return "unknown"
