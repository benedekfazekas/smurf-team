"""Validate a single Smurf Team EDN message, without resolving references."""

import argparse
from datetime import datetime
from pathlib import Path
import re
import shutil
import subprocess
import sys

from read_edn import EdnError, EdnSet, Keyword, Map, Reference, Vector, read_file


_HERE = Path(__file__).resolve().parent
_MISSING = object()
_ID = re.compile(r"[a-z][a-z0-9-]*")
_TIMESTAMP = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.[0-9]{3}Z"
)


class SchemaError(ValueError):
    def __init__(self, path, message):
        self.path = tuple(path)
        location = " ".join(":" + part.name if isinstance(part, Keyword) else str(part)
                            for part in self.path)
        super().__init__(f"[{location}]: {message}")


def _get(mapping, key, default=None):
    return mapping.get(Keyword(key), default)


def _at(value, path):
    for key in path:
        if not isinstance(value, Map):
            return _MISSING
        value = value.get(key, _MISSING)
    return value


def _timestamp(value):
    match = _TIMESTAMP.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return False
    try:
        datetime(*map(int, match.groups()))
    except ValueError:
        return False
    return True


_LEAVES = {
    "string": lambda value: isinstance(value, str),
    "keyword": lambda value: isinstance(value, Keyword),
    "map": lambda value: isinstance(value, Map),
    "nil": lambda value: value is None,
    "id": lambda value: isinstance(value, str) and _ID.fullmatch(value),
    "positive-integer": lambda value: type(value) is int and value > 0,
    "timestamp": _timestamp,
    "path": lambda value: isinstance(value, str) and "\\" not in value
    and "\0" not in value and not {"", ".", ".."}.intersection(value.split("/")),
}


class MessageValidator:
    def __init__(self):
        self.schemas = read_file(_HERE / "message_schemas.edn")

    def validate(self, message):
        """Raise SchemaError at the first invalid path, or return None."""
        self._validate(_get(self.schemas, "envelope"), message, ())
        message_type = _get(message, "type")
        body = _get(self.schemas, "bodies").get(message_type)
        if body is None:
            reason = "Unsupported extension message type" if "/" in message_type.name else "Unknown message type"
            raise SchemaError((Keyword("type"),), reason)
        self._validate(body, _get(message, "body"), (Keyword("body"),))
        for source, expected, target, yes, *no in _get(self.schemas, "checks").get(message_type, ()):
            actual = _at(message, source)
            matches = (actual is not _MISSING if expected == Keyword("present")
                       else type(actual) is type(expected) and actual == expected)
            if matches or no:
                self._validate(yes if matches else no[0], _at(message, target), target)

    def _map(self, entries, value, path):
        self._validate(Keyword("map"), value, path)
        groups = _get(self.schemas, "fields")
        fields = [field for entry in entries
                  for field in (groups[entry] if isinstance(entry, Keyword) else (entry,))]
        for key, schema, *optional in fields:
            current = path + (key,)
            if key in value:
                self._validate(schema, value[key], current)
            elif not optional:
                raise SchemaError(current, "Missing required key")
        known = {entry[0] for entry in fields}
        extras = [key for key in value if key not in known]
        if any(not isinstance(key, Keyword) for key in extras):
            raise SchemaError(path, "Map keys must be keywords")
        if extras:
            key = min(extras, key=lambda item: item.name)
            raise SchemaError(path + (key,), "Unexpected key")

    def _collection(self, kind, schema, options, value, path):
        is_vector = kind == "vector"
        if not isinstance(value, Vector if is_vector else EdnSet):
            raise SchemaError(path, f"Expected :{kind}")
        minimum = _get(options, "min", 0)
        if len(value) < minimum:
            raise SchemaError(path, f"Expected at least {minimum} item(s)")
        for index, item in enumerate(value):
            self._validate(schema, item, path + (index,) if is_vector else path)
        key = _get(options, "distinct-by")
        if key is not None:
            seen = set()
            for index, item in enumerate(value):
                if item[key] in seen:
                    raise SchemaError(path + (index, key), "Duplicate ID")
                seen.add(item[key])

    def _rule(self, value, path):
        rules = _get(self.schemas, "rules")
        pending = [(Keyword("rule"), value, path)]
        while pending:
            schema, rule, current = pending.pop()
            if schema != Keyword("rule"):
                self._validate(schema, rule, current)
                continue
            if not isinstance(rule, Vector) or not rule:
                raise SchemaError(current, "Expected a nonempty rule vector")
            form = rules.get(rule[0])
            if form is None:
                raise SchemaError(current + (0,), "Unknown rule operator")
            repeat = _get(form, "repeat")
            count = len(rule) - 1
            if repeat is not None:
                if count < _get(form, "min"):
                    raise SchemaError(current, "Too few rule operands")
                args = (repeat,) * count
            else:
                args = _get(form, "args")
                if count != len(args):
                    raise SchemaError(current, "Wrong number of rule operands")
            pending.extend((args[i - 1], rule[i], current + (i,))
                           for i in range(count, 0, -1))

    def _validate(self, schema, value, path):
        if isinstance(schema, Keyword):
            if schema.name == "rule":
                self._rule(value, path)
            elif not _LEAVES[schema.name](value):
                raise SchemaError(path, f"Expected :{schema.name}")
            return

        op, *args = schema
        if op.name == "map":
            self._map(args, value, path)
        elif op.name in ("vector", "set"):
            self._collection(op.name, args[0], args[1] if len(args) > 1 else {}, value, path)
        elif op.name == "maybe":
            if value is not None:
                self._validate(args[0], value, path)
        elif op.name == "ref":
            if not isinstance(value, Reference) or (args and value.kind != args[0]):
                kind = args[0] + " " if args else ""
                raise SchemaError(path, f"Expected {kind}#smurf/ref")
        elif op.name == "enum":
            if value not in args:
                choices = ", ".join(":" + item.name for item in args)
                raise SchemaError(path, f"Expected one of {choices}")
        elif op.name == "or":
            for option in args:
                try:
                    self._validate(option, value, path)
                    return
                except SchemaError:
                    pass
            raise SchemaError(path, "Value does not match any allowed shape")
        else:
            raise ValueError(f"Unknown schema operator :{op.name}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate one Smurf Team EDN message.")
    parser.add_argument("--python", action="store_true", help="use Python even if bb is installed")
    parser.add_argument("file")
    args = parser.parse_args(argv)
    try:
        bb = None if args.python else shutil.which("bb")
        if bb:
            return subprocess.call([bb, "--classpath", str(_HERE),
                                    str(_HERE / "validate_message.clj"), "--", args.file])
        MessageValidator().validate(read_file(args.file))
    except (EdnError, SchemaError, OSError) as error:
        print(f"{args.file}:{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
