"""Strict, non-evaluating reader for the Smurf Team EDN subset."""

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import namedtuple
from collections.abc import Mapping, Set
from pathlib import Path


_SEPARATORS = " \t\r\n,"
_OPENERS = {"[": "]", "{": "}", "#{": "}"}
_LEXEME = re.compile(
    r'[ \t\r\n,]+|#\{|[\[\]{}]|"(?:[^"\\\x00-\x1f]|\\["\\nrtbf])*"'
    r'|([^ \t\r\n,\[\]{}"]+)'
)
_INTEGER = re.compile(r"(?:0|-?[1-9][0-9]*)")
_KEYWORD = re.compile(r":[a-z][a-z0-9-]*(?:/[a-z][a-z0-9-]*)?")
_REFERENCE = re.compile(r"(message|artifact)/([a-z][a-z0-9-]*)@([1-9][0-9]*)#([0-9a-f]{64})")
_LITERALS = {"true": True, "false": False, "nil": None}
_MISSING = object()


def _key(value):
    # Python otherwise treats False and 0, and True and 1, as equal keys.
    if isinstance(value, (Vector, Map, EdnSet)):
        return dump_json(value)
    return type(value), value


class _TypedTuple(tuple):
    __slots__ = ()

    def __eq__(self, other):
        return type(self) is type(other) and self._typed_items() == other._typed_items()

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash(self._typed_items())

    def _typed_items(self):
        return tuple(_key(item) for item in self)


class Keyword(_TypedTuple, namedtuple("Keyword", "name")):
    """A keyword name, without the leading colon."""

    __slots__ = ()


class Reference(_TypedTuple, namedtuple("Reference", "kind id revision digest")):
    """A #smurf/ref value."""

    __slots__ = ()


class Vector(_TypedTuple):
    __slots__ = ()

    def __eq__(self, other):
        return type(other) is Vector and _key(self) == _key(other)

    def __hash__(self):
        return hash(_key(self))


class Map(Mapping):
    def __init__(self, entries):
        self._entries = entries

    def __getitem__(self, value):
        return self._entries[_key(value)][1]

    def __iter__(self):
        return (key for key, _ in self._entries.values())

    def __len__(self):
        return len(self._entries)

    def __eq__(self, other):
        return type(other) is Map and _key(self) == _key(other)

    def __hash__(self):
        return hash(_key(self))


class EdnSet(Set):
    def __init__(self, members):
        self._members = members

    def __contains__(self, value):
        return _key(value) in self._members

    def __iter__(self):
        return iter(self._members.values())

    def __len__(self):
        return len(self._members)

    def __eq__(self, other):
        return type(other) is EdnSet and self._members.keys() == other._members.keys()

    def __hash__(self):
        return hash(_key(self))

    @classmethod
    def _from_iterable(cls, items):
        return cls({_key(item): item for item in items})


class EdnError(ValueError):
    def __init__(self, source, offset, message):
        lines = re.split(r"\r\n|\r|\n", source[:offset])
        self.line = len(lines)
        self.column = len(lines[-1]) + 1
        self.message = message
        super().__init__(f"{self.line}:{self.column}: {message}")


def _int64(source, offset, token):
    if len(token.lstrip("-")) <= 19:
        value = int(token)
        if -(2 ** 63) <= value < 2 ** 63:
            return value
    raise EdnError(source, offset, "Integer outside signed 64-bit range")


def _atom(source, start, end, atom):
    if atom is None:
        return json.loads(source[start:end]), end
    if atom in _LITERALS:
        return _LITERALS[atom], end
    if _KEYWORD.fullmatch(atom):
        return Keyword(atom[1:]), end
    if _INTEGER.fullmatch(atom):
        return _int64(source, start, atom), end
    if atom != "#smurf/ref":
        raise EdnError(source, start, "Token outside the EDN subset")

    if end == len(source) or source[end] not in _SEPARATORS:
        raise EdnError(source, end, "Expected a separator after #smurf/ref")
    while end < len(source) and source[end] in _SEPARATORS:
        end += 1
    match = _LEXEME.match(source, end)
    if not match or source[end] != '"':
        raise EdnError(source, end, "Expected a string after #smurf/ref")
    value = _REFERENCE.fullmatch(json.loads(match.group()))
    if not value:
        raise EdnError(source, end, "Invalid #smurf/ref value")
    kind, identifier, revision, digest = value.groups()
    revision = _int64(source, end, revision)
    if kind == "message" and revision != 1:
        raise EdnError(source, end, "Message reference revision must be 1")
    return Reference(kind, identifier, revision, digest), match.end()


def _collection(source, opener, items, end):
    if opener == "[":
        return Vector(value for _, value in items)
    if opener == "{":
        if len(items) % 2:
            raise EdnError(source, end, "Map key without a value")
        entries = {}
        for index in range(0, len(items), 2):
            position, value = items[index]
            key = _key(value)
            if key in entries:
                raise EdnError(source, position, "Duplicate map key")
            entries[key] = value, items[index + 1][1]
        return Map(entries)
    members = {}
    for position, value in items:
        key = _key(value)
        if key in members:
            raise EdnError(source, position, "Duplicate set member")
        members[key] = value
    return EdnSet(members)


def read_value(source):
    """Read exactly one EDN value from text, without checking its message schema."""
    frames = []
    root = _MISSING
    offset = 0
    while offset < len(source):
        if source[offset] in _SEPARATORS:
            offset += 1
            continue
        start = offset
        if root is not _MISSING:
            raise EdnError(source, start, "Trailing input")
        match = _LEXEME.match(source, start)
        if not match:
            raise EdnError(source, start, "Invalid string literal")
        token = match.group()
        offset = match.end()
        if token in _OPENERS:
            frames.append((token, start, []))
            continue
        if token in ("]", "}"):
            if not frames or _OPENERS[frames[-1][0]] != token:
                raise EdnError(source, start, "Unmatched delimiter")
            opener, position, items = frames.pop()
            value = _collection(source, opener, items, start)
            start = position
        else:
            value, offset = _atom(source, start, offset, match.group(1))
        if frames:
            frames[-1][2].append((start, value))
        else:
            root = value
    if frames:
        raise EdnError(source, offset, "Unclosed collection")
    if root is _MISSING:
        raise EdnError(source, offset, "Expected an EDN value")
    return root


def read_file(path):
    data = Path(path).read_bytes()
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError as error:
        prefix = data[:error.start].decode("utf-8")
        raise EdnError(prefix, len(prefix), "Invalid UTF-8") from None
    return read_value(source)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _sort_key(value):
    # Match the JVM's UTF-16 ordering, including supplementary characters.
    return value.encode("utf-16-be")


def _json_text(fragment):
    pending = [fragment]
    text = []
    while pending:
        part = pending.pop()
        if isinstance(part, str):
            text.append(part)
        else:
            pending.extend(reversed(part))
    return "".join(text)


def _scalar(value):
    if isinstance(value, Keyword):
        return ["keyword", value.name]
    if isinstance(value, Reference):
        return ["ref", value.kind, value.id, str(value.revision), value.digest]
    if type(value) is int:
        return ["int", str(value)]
    return value


def dump_json(value):
    """Dump a parsed value as deterministic JSON, keeping EDN types distinct."""
    # Keep fragments until sorting or final output needs their text.
    pending = [("value", value)]
    fragments = []
    while pending:
        kind, node = pending.pop()
        if kind == "value":
            if isinstance(node, Map):
                kind = "map"
                children = tuple(item for pair in node._entries.values() for item in pair)
            elif isinstance(node, EdnSet):
                kind, children = "set", tuple(node)
            elif isinstance(node, Vector):
                kind, children = "vector", node
            else:
                fragments.append(_json(_scalar(node)))
                continue
            pending.append((kind, len(children)))
            pending.extend(("value", item) for item in reversed(children))
            continue
        start = len(fragments) - node
        parts = fragments[start:]
        del fragments[start:]
        if kind == "map":
            entries = [(_json_text(parts[index]), parts[index + 1])
                       for index in range(0, len(parts), 2)]
            entries.sort(key=lambda pair: _sort_key(pair[0]))
            parts = [("[", key, ",", item, "]") for key, item in entries]
        elif kind == "set":
            parts = sorted(map(_json_text, parts), key=_sort_key)
        group = [f'["{kind}",[']
        for index, part in enumerate(parts):
            if index:
                group.append(",")
            group.append(part)
        group.append("]]")
        fragments.append(group)
    return _json_text(fragments[0])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check one Smurf Team EDN value.")
    parser.add_argument("--dump-json", action="store_true", help="print a typed JSON dump")
    parser.add_argument("--python", action="store_true", help="use Python even if bb is installed")
    parser.add_argument("file")
    args = parser.parse_args(argv)
    try:
        bb = None if args.python else shutil.which("bb")
        if bb:
            command = [bb, str(Path(__file__).with_suffix(".clj"))]
            if args.dump_json:
                command.append("--dump-json")
            return subprocess.call(command + ["--", args.file])
        value = read_file(args.file)
        if args.dump_json:
            sys.stdout.buffer.write(dump_json(value).encode("utf-8") + b"\n")
    except (EdnError, OSError) as error:
        print(f"{args.file}:{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
