from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .config import RootRule, Settings
from .policy import AccessDenied, check_config


def is_reparse_point(path: Path) -> bool:
    try:
        info=path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return bool(stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400)


def _norm(path:Path)->str:
    return os.path.normcase(os.path.normpath(str(path)))


def _contains(root:Path,candidate:Path)->bool:
    try:
        return os.path.commonpath([_norm(root),_norm(candidate)])==_norm(root)
    except ValueError:
        return False


def check_components(path):
    for entry in [*reversed(path.parents),path]:
        try:
            info=entry.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            raise AccessDenied() from exc
        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise AccessDenied()
        if not stat.S_ISDIR(info.st_mode) and (
            entry!=path or info.st_nlink!=1 or not stat.S_ISREG(info.st_mode)
        ):
            raise AccessDenied()


def pin_directory(path):
    import win32file as w
    import pywintypes
    try:
        h=w.CreateFile(str(path),0x80,3,None,3,0x02200000,None)
        try:
            attr=w.GetFileInformationByHandle(h)[0]
            actual=Path(w.GetFinalPathNameByHandle(h,0).removeprefix("\\\\?\\"))
            if not attr&16 or attr&0x400 or actual!=path:
                raise AccessDenied()
            return h
        except Exception:
            h.Close()
            raise
    except pywintypes.error as exc:
        raise AccessDenied() from exc


@contextmanager
def pinned(*directories):
    handles=[]
    seen=set()
    try:
        for directory in directories:
            for d in [*reversed(directory.parents),directory]:
                if d in seen:
                    continue
                seen.add(d)
                if os.name=="nt":
                    handles.append(pin_directory(d))
                elif is_reparse_point(d):
                    raise AccessDenied()
        yield
    finally:
        for h in reversed(handles):
            h.Close()


@dataclass(frozen=True)
class AuthorizedPath:
    path:Path
    rule:RootRule


class AccessGuard:
    def __init__(self,settings:Settings):
        self.settings=settings
        self.policy=settings.policy

    def current(self):
        check_config(self.settings)

    def _absolute(self,raw_path):
        if not isinstance(raw_path,str) or not raw_path.strip() or "\0" in raw_path:
            raise AccessDenied()
        path=Path(raw_path).expanduser()
        if not path.is_absolute() or str(path).startswith(("\\\\","//")):
            raise AccessDenied()
        self.policy.check(path)
        for part in path.parts[1:]:
            reserved=os.path.isreserved(part) if hasattr(os.path,"isreserved") else PureWindowsPath(part).is_reserved()
            if reserved:
                raise AccessDenied()
        return path

    def _select_rule(self,candidate,permission):
        self.policy.check(candidate)
        matching=[rule for rule in self.settings.allowed_roots if permission in rule.permissions
                  and _contains(rule.path,candidate)]
        if not matching:
            raise AccessDenied()
        return max(matching,key=lambda rule:len(_norm(rule.path)))

    def authorize(self,raw_path,permission,*,must_exist=True):
        self.current()
        if permission not in {"read","write","delete"}:
            raise ValueError("unsupported permission")
        path=self._absolute(raw_path)
        self._select_rule(path,permission)
        check_components(path)
        try:
            candidate=path.resolve(strict=must_exist)
        except FileNotFoundError:
            raise FileNotFoundError("path does not exist") from None
        except (OSError,RuntimeError) as exc:
            raise AccessDenied() from exc
        if candidate!=path:
            raise AccessDenied()
        rule=self._select_rule(candidate,permission)
        return AuthorizedPath(candidate,rule)

    def visible(self,path):
        try:
            self._select_rule(path,"read")
            check_components(path)
            return path.resolve(strict=True)==path
        except (OSError,RuntimeError):
            return False

    def authorize_existing(self,raw_path,permission):
        return self.authorize(raw_path,permission,must_exist=True)

    def authorize_target(self,raw_path,permission):
        return self.authorize(raw_path,permission,must_exist=False)

    def ensure_parent(self,target,permission="write"):
        return self.authorize_existing(str(target.parent),permission)

    def assert_not_root(self,path):
        if any(_contains(path,rule.path) for rule in self.settings.allowed_roots):
            raise AccessDenied()

@contextmanager
def internal_file(path,mode):
    """Server-owned files never inherit the access policy of a client root."""
    with pinned(path.parent):
        check_components(path)
        with path.open(mode) as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not os.path.samestat(info,path.lstat()):
                raise AccessDenied()
            yield stream
