"""Typed structures for codemate records (Python 3.8+ stdlib)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, TypedDict

SourceSpan = Tuple[str, int, int]


class EntryDict(TypedDict, total=False):
    id: str
    title: str
    ref: str
    lines: List[str]
    src: List[SourceSpan]
    partial: bool
    keep: str
    verify: str
    verified: bool
    on: Dict[str, str]


class ClosedPlace(TypedDict, total=False):
    file: str
    line: int
    text: str
    near: List[str]
    why: str
    id: str
    below: List[str]


class ScopeDict(TypedDict):
    request: str
    open: List[ClosedPlace]
    files: List[str]


class WaitingRule(TypedDict):
    line: str
    rule: str
    where: str
    branch: str
    now: str
    note: str


class FileReviewDict(TypedDict):
    path: str
    repo: str
    file: str
    base: str
    new: bool
    names: List[str]
    opened: List[str]
    rows: List[str]
    rules: Dict[str, str]
    shared: List[Tuple[str, List[str]]]
    lines: int
    bad: int
    skip: str
    gone: int


class HandoffDict(TypedDict, total=False):
    root: str
    branch: str
    request: str
    scope: str
    files: List[str]
    alerts: List[str]
    notes: List[str]
    updated: float


@dataclass
class SourceState:
    code: str
    reason: str
    new_start: Optional[int] = None
    certain: bool = False


@dataclass
class HandoffRecord:
    root: str
    branch: str = ''
    request: str = ''
    scope: str = ''
    files: List[str] = field(default_factory=list)
    alerts: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    updated: float = 0.0
