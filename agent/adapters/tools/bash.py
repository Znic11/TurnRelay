"""Read-only Bash operations in an administrator-selected shared directory."""
from pathlib import Path
import subprocess
from typing import Literal

from .registry import Arguments, ToolHandler


class BashArgs(Arguments):
    command: Literal["pwd", "ls"]


class BashTool(ToolHandler[BashArgs]):
    name = "bash"
    description = "Run pwd or ls in the configured shared workspace. ls lists at most 100 visible entries."
    arguments = BashArgs
    approval = True

    def __init__(self, workspace):
        self.workspace = Path(workspace).resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("TURNRELAY_BASH_ROOT must be a directory")

    def run(self, owner, args, operation):
        # Only constant scripts reach Bash; neither arguments nor environment contain user shell code.
        scripts = {"pwd": "pwd -P", "ls": "find . -mindepth 1 -maxdepth 1 ! -name '.*' -printf '%f\\n' | head -n 100"}
        try:
            result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", scripts[args.command]],
                                    cwd=self.workspace, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=3, check=True)
        except (subprocess.SubprocessError, OSError):
            return "Workspace command unavailable."
        return result.stdout.decode("utf-8", "replace")[:4000] or "(empty directory)"
