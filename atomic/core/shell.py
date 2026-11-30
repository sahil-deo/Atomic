"""Command classes for shell.run: read-only commands run at once, others need a card, a short list is refused.

Classification parses the command (it does not trust patterns alone). A command is read-only only if every part is a
known read-only program with harmless arguments, joined by pipes or && / ; / ||. Redirects, substitution, unknown
programs and anything unsure need approval. Covers the common commands of zsh, bash and PowerShell.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import sys

POSIX_READ = {
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "ag", "find", "fd", "pwd", "which", "whereis", "type",
    "file", "stat", "du", "df", "ps", "uptime", "whoami", "id", "date", "cal", "echo", "printf", "tree", "uname", "sw_vers",
    "hostname", "basename", "dirname", "realpath", "readlink", "sort", "uniq", "cut", "tr", "column", "jq", "nl", "diff", "cmp",
    "md5", "shasum", "sha256sum", "md5sum", "lsof", "vm_stat", "free", "printenv", "env", "true", "test", "seq", "xxd", "od",
    "git", "brew", "npm", "pnpm", "yarn", "pip", "pip3", "uv", "node", "python", "python3", "ruby", "go", "cargo", "rustc",
    "java", "docker", "ollama", "dpkg", "apt", "rpm", "systemctl", "journalctl", "mdfind", "mdls", "sysctl", "awk", "sed",
}
GIT_READ = {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "blame", "describe", "tag",
            "shortlog", "config", "stash", "reflog", "grep", "ls-remote", "worktree", "--version"}
SUBCOMMAND_READ = {
    "brew": {"list", "info", "search", "outdated", "deps", "leaves", "config", "--version"},
    "npm": {"ls", "list", "view", "info", "outdated", "--version", "-v", "root", "prefix", "run"},
    "pnpm": {"ls", "list", "outdated", "--version"}, "yarn": {"list", "info", "--version"},
    "pip": {"list", "show", "freeze", "--version", "check"}, "pip3": {"list", "show", "freeze", "--version", "check"},
    "uv": {"--version", "tree"}, "docker": {"ps", "images", "version", "info", "logs", "inspect", "stats"},
    "ollama": {"list", "ps", "show", "--version", "-v"}, "cargo": {"--version", "tree", "metadata"},
    "dpkg": {"-l", "--list", "-s", "--status", "-L"}, "apt": {"list", "show", "search", "policy"}, "rpm": {"-q", "-qa", "-qi", "-ql"},
    "systemctl": {"status", "list-units", "list-unit-files", "is-active", "is-enabled", "show"},
}
VERSION_ONLY = {"node", "python", "python3", "ruby", "go", "rustc", "java"}

PS_READ = {
    "get-childitem", "gci", "dir", "ls", "get-content", "gc", "cat", "type", "get-location", "gl", "pwd", "get-item", "gi",
    "get-itemproperty", "gp", "test-path", "resolve-path", "select-string", "sls", "measure-object", "measure", "get-process",
    "gps", "ps", "get-service", "gsv", "get-date", "get-command", "gcm", "where-object", "where", "?", "select-object", "select",
    "sort-object", "sort", "format-table", "ft", "format-list", "fl", "out-string", "get-host", "write-output", "echo",
    "get-filehash", "get-psdrive", "get-volume", "get-computerinfo", "hostname", "whoami", "get-variable", "get-help",
    "group-object", "convertto-json", "convertfrom-json", "get-member", "foreach-object", "%", "git", "where.exe", "ipconfig",
}
PS_WRITE = {"remove-item", "rm", "del", "erase", "rd", "rmdir", "ri", "set-content", "sc", "add-content", "ac", "out-file",
            "new-item", "ni", "mkdir", "md", "move-item", "mv", "move", "mi", "copy-item", "cp", "copy", "cpi", "rename-item",
            "ren", "rni", "set-item", "si", "set-itemproperty", "sp", "invoke-webrequest", "iwr", "curl", "wget",
            "invoke-restmethod", "irm", "invoke-expression", "iex", "start-process", "saps", "start", "stop-process", "kill",
            "spps", "set-executionpolicy", "install-module", "install-package"}

REFUSE_PROGRAMS = {"sudo", "su", "doas", "mkfs", "fdisk", "diskutil", "dd", "shutdown", "reboot", "halt", "poweroff", "csrutil",
                   "launchctl", "format", "format-volume", "clear-disk", "initialize-disk", "stop-computer", "restart-computer",
                   "diskpart", "bcdedit", "security"}
SECRET_PATHS = re.compile(r"(^|[/\\])(\.ssh|\.aws|\.gnupg|\.netrc|id_rsa\w*|id_ed25519\w*|\.npmrc|\.pypirc|\.kube)([/\\]|$)")

WARNINGS = [
    (r"\brm\b.*\s-\w*[rRf]|remove-item.*-recurse", "deletes files (recursive or forced)"),
    (r"\b(curl|wget|ssh|scp|rsync|sftp|ftp|nc|telnet|invoke-webrequest|iwr|invoke-restmethod|irm)\b", "uses the network"),
    (r"\b(pip3?|npm|pnpm|yarn|brew|uv|cargo|gem|apt|apt-get|dnf|yum|winget|choco|scoop)\s+(install|add|upgrade|update|uninstall|remove)\b",
     "installs or removes software"),
    (r"\bgit\s+(push|pull|fetch|clone)\b", "uses the network (git)"),
    (r"\|\s*(sh|bash|zsh|python3?|node|ruby|perl|iex|invoke-expression)\b", "runs code piped in from another command"),
    (r"\b(chmod|chown|chgrp|xattr|icacls|takeown)\b", "changes permissions"),
    (r"(^|[^>2])>(?!&)|\bout-file\b|\bset-content\b", "writes or overwrites a file"),
    (r"\bgit\s+(reset\s+--hard|clean\s+-\w*f|checkout\s+--\s|restore\b)", "discards changes"),
    (r"\b(kill|killall|pkill|stop-process)\b", "stops processes"),
]


def default_shell() -> tuple[str, str]:
    """(kind, path): the owner's default shell. kind is posix or powershell."""
    if sys.platform == "win32":
        ps = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
        return "powershell", ps
    sh = os.environ.get("SHELL") or shutil.which("zsh") or shutil.which("bash") or "/bin/sh"
    return "posix", sh


def argv(command: str, kind: str, path: str) -> list[str]:
    if kind == "powershell":
        return [path, "-NoProfile", "-NonInteractive", "-Command", command]
    return [path, "-c", command]


def _tokens(cmd: str) -> list[str] | None:
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>()")
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return None


def _segments(tokens: list[str]) -> list[list[str]] | None:
    """Split on | && || ; — None if any other shell syntax (redirects, subshells, background) appears."""
    segs, cur = [], []
    for t in tokens:
        if t in ("|", "&&", "||", ";"):
            segs.append(cur)
            cur = []
        elif t and set(t) <= set(";&|<>()"):
            return None
        else:
            cur.append(t)
    segs.append(cur)
    return segs


def _posix_read(seg: list[str]) -> bool:
    if not seg:
        return False
    prog, args = os.path.basename(seg[0]), seg[1:]
    if prog not in POSIX_READ:
        return False
    if prog in VERSION_ONLY:
        return args in (["--version"], ["-V"], ["-v"], ["version"])
    if prog in ("env", "hostname"):
        return not args
    if prog == "sed":
        return "-i" not in args and not any(a.startswith("-i") or "w " in a for a in args)
    if prog == "awk":
        return not any("system" in a or ">" in a for a in args)
    if prog == "sysctl":
        return not any(a == "-w" or "=" in a for a in args)
    if prog == "git":
        sub = next((a for a in args if not a.startswith("-")), args[0] if args else None)
        if sub not in GIT_READ:
            return False
        bad = {"branch": {"-d", "-D", "-m", "-M", "--delete", "--move", "-c", "-C", "-f"},
               "remote": {"add", "remove", "rm", "rename", "set-url", "prune"}, "tag": {"-d", "--delete", "-a", "-s", "-f"},
               "worktree": {"add", "remove", "prune", "move"}}
        if sub in bad and bad[sub] & set(args):
            return False
        if sub == "stash" and not (len(args) >= 2 and args[1] in ("list", "show")):
            return False
        if sub == "config" and not {"--get", "--list", "-l", "--get-all"} & set(args):
            return False
        if sub in ("tag", "branch") and len([a for a in args if not a.startswith("-")]) > 1 and not {"-l", "--list"} & set(args):
            return False
        return True
    if prog in SUBCOMMAND_READ:
        first = next((a for a in args if not a.startswith("-")), args[0] if args else None)
        if prog == "npm" and first == "run":
            return False   # package scripts can do anything: ask
        if prog == "uv" and args[:1] == ["pip"]:
            return len(args) >= 2 and args[1] in ("list", "show", "freeze", "tree")
        return first in SUBCOMMAND_READ[prog] or bool(args and args[0] in SUBCOMMAND_READ[prog])
    if prog in ("find", "fd") and {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls", "-x", "-X", "--exec", "--exec-batch"} & set(args):
        return False
    if prog == "sort" and any(a == "-o" or a.startswith("--output") for a in args):
        return False
    if prog == "tree" and "-o" in args:
        return False
    return True


def _ps_segments(cmd: str) -> list[list[str]] | None:
    if re.search(r"[>`]|\$\(|@\(|&\s*\{|\.\s*\{|\binvoke-", cmd, re.I):
        return None
    parts = re.split(r"\s*(?:\|\||&&|\||;)\s*", cmd.strip())
    out = []
    for p in parts:
        try:
            out.append(shlex.split(p, posix=False))
        except ValueError:
            return None
    return out


def _ps_read(seg: list[str]) -> bool:
    if not seg:
        return False
    prog = seg[0].lower()
    if prog in PS_WRITE:
        return False
    if prog == "git":
        return _posix_read(seg)
    if prog in ("foreach-object", "%", "where-object", "where", "?"):
        body = " ".join(seg[1:]).lower()
        return not any(w in body for w in PS_WRITE)
    return prog in PS_READ


def classify(command: str, kind: str | None = None) -> dict:
    """{"class": "read" | "approve" | "refuse", "reason": str, "warnings": [str]}"""
    kind = kind or default_shell()[0]
    raw = (command or "").strip()
    low = raw.lower()
    if not raw:
        return {"class": "refuse", "reason": "There is no command.", "warnings": []}
    if len(raw) > 4000:
        return {"class": "refuse", "reason": "That command is too long.", "warnings": []}
    if re.search(r":\s*\(\s*\)\s*\{.*:\s*\|\s*:", raw):
        return {"class": "refuse", "reason": "That looks like a fork bomb.", "warnings": []}
    if re.search(r"\brm\s+(-\w+\s+)*(/|~|\$HOME|/Users|/home|/Users/[^/\s]+|/home/[^/\s]+)/?\*?\s*($|[;&|])", raw) or \
            re.search(r"remove-item\s+.*(c:\\\s*$|c:\\\*|\$home\b|~\s*$|\$env:userprofile)", low):
        return {"class": "refuse", "reason": "That would delete your home folder or a whole disk.", "warnings": []}
    if re.search(r"\b(sudo|doas)\b", low) or re.search(r"(^|[;|&(]\s*)(" + "|".join(sorted(REFUSE_PROGRAMS, key=len, reverse=True)) + r")(\s|$)", low):
        return {"class": "refuse", "reason": "Commands that need admin rights or change disks, the system or the keychain are not run by the agent. Run them yourself in the terminal.", "warnings": []}
    if re.search(r"(^|[\s/'\"=])(~/|\$HOME/)?\.atomic\b|atomic[/\\]secrets\.json", raw) or "keyring" in low:
        return {"class": "refuse", "reason": "Atomic's own secrets are off limits to the agent.", "warnings": []}
    warnings = sorted({w for pat, w in WARNINGS if re.search(pat, low)})
    if SECRET_PATHS.search(raw):
        return {"class": "approve", "reason": "It touches a folder with keys or credentials.", "warnings": warnings + ["reads or changes credentials"]}
    read = False
    if kind == "powershell":
        segs = _ps_segments(raw)
        read = segs is not None and all(_ps_read(s) for s in segs)
    else:
        m = re.fullmatch(r"cd\s+(\"[^\"]*\"|'[^']*'|[^\s;&|<>$`]+)\s*(&&|;)\s*(.+)", raw, re.S)
        body = m.group(3) if m else raw
        if not re.search(r"[`$]\(|`|\$\{|<\(|>\(", body):
            toks = _tokens(body)
            segs = _segments(toks) if toks else None
            read = segs is not None and all(_posix_read(s) for s in segs)
    if read:
        return {"class": "read", "reason": "Only looks at things.", "warnings": []}
    return {"class": "approve", "reason": "It may change things.", "warnings": warnings}
