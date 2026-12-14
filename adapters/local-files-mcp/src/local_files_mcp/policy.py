"""Immutable deny rules for clients. Service-owned I/O has a separate trusted boundary."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PureWindowsPath

DEFAULT_COMPONENTS = tuple([".ssh",".aws",".gnupg",".azure",".kube",".netrc","_netrc",".npmrc",".pypirc",".git-credentials",".env",".env.*","auth.json","auth.json.*","credentials","credentials.json","credentials.json.*","credentials*.json","token","token.json","tokens.json","token.txt","tokens.txt","*_token.json","*_tokens.json","secrets.json","secrets.yaml","secrets.yml","client_secret*.json","service-account*.json","*.pem","*.key","*.pfx","*.p12","*.ppk","*.jks","id_rsa","id_dsa","id_ecdsa","id_ed25519","cookies","cookies-*","cookies.sqlite","cookies.sqlite-*","cookies.txt","Login Data","Login Data-*","Local State","key4.db","logins.json","local-files-extract-receipts",".inspection-*"])
SHORT_ALIAS = re.compile(r"^[^ .]{1,6}~[0-9]+(?:\.[^.]{0,3})?$", re.I)


class AccessDenied(PermissionError):
    """No client-visible path or policy details on refusal."""

    def __init__(self,*_):
        super().__init__("access denied")


def normalized(part):
    return part.rstrip(". ").casefold()


@dataclass(frozen=True)
class Policy:
    paths: tuple[Path,...] = ()
    components: tuple[str,...] = ()

    @cached_property
    def patterns(self):
        names = {name.casefold() for name in (*DEFAULT_COMPONENTS,*self.components)}
        return tuple(re.compile(fnmatch.translate(name)) for name in sorted(names))

    @cached_property
    def prefixes(self):
        return frozenset(tuple(map(normalized,p.parts)) for p in self.paths)

    @cached_property
    def version(self):
        data=[sorted(self.prefixes),[x.pattern for x in self.patterns]]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()

    def blocked_part(self,part):
        name=normalized(part)
        return bool(
            part!=part.rstrip(" .") or ":" in part or not name or SHORT_ALIAS.match(name)
            or any(pattern.fullmatch(name) for pattern in self.patterns)
        )

    def blocked(self,path):
        parts=path.parts[1:] if path.anchor else path.parts
        if any(self.blocked_part(part) for part in parts):
            return True
        names=tuple(map(normalized,path.parts))
        if any(names[:i] in self.prefixes for i in range(1,len(names)+1)):
            return True
        return any(names[i:i+2]==(".codex",".credentials") for i in range(len(names)-1))

    def check(self,path):
        if self.blocked(path):
            raise AccessDenied()

    def member(self,name):
        # Both path separators count, whether or not the archive was made on Windows.
        parts=PureWindowsPath(name).parts
        for part in parts:
            if part not in ("\\","..",".") and self.blocked_part(part):
                raise AccessDenied()
        if any(tuple(map(normalized,parts[i:i+2]))==(".codex",".credentials") for i in range(len(parts)-1)):
            raise AccessDenied()


def build_policy(config,audit,paths=(),components=()):
    protected=list(paths)
    if config.is_absolute():
        protected.extend([config,Path(str(config)+".bak"),Path(str(config)+".tmp")])
    if audit.is_absolute():
        protected.extend([audit,audit.parent/"local-files-extract-receipts"])
    appdata=os.environ.get("APPDATA")
    if appdata:
        base=Path(appdata)/"ConstantineHub"
        protected.extend([base/"local-files-mcp.json",base/"local-files-audit.jsonl"])
    return Policy(tuple(dict.fromkeys(protected)),tuple(components))


def check_config(settings):
    """Policy changes require a fresh initialization, never use a stale allowlist."""
    if settings.config_digest is None:
        return
    try:
        from .security import internal_file
        with internal_file(settings.config_path,"rb") as f:
            data=f.read(1048577)
    except OSError as exc:
        raise AccessDenied() from exc
    if hashlib.sha256(data).hexdigest()!=settings.config_digest:
        raise AccessDenied()


def parse_denials(data):
    paths=data.get("deny_paths",[])
    components=data.get("deny_components",[])
    if not all(isinstance(group,list) and len(group)<=256 for group in (paths,components)):
        raise ValueError
    result=[]
    for item in paths:
        if not isinstance(item,str) or not item or len(item)>1024:
            raise ValueError
        path=Path(os.path.expandvars(item)).expanduser()
        if not path.is_absolute() or ".." in path.parts or any(c in str(path) for c in "*?\0%"):
            raise ValueError
        result.append(path)
    if any(not isinstance(item,str) or not item.strip() or len(item)>128 or
           any(c in item for c in "/\\:\0") for item in components):
        raise ValueError
    return tuple(result),tuple(components)
