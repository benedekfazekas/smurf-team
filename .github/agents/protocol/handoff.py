"""Seal, verify and forward EDN handoffs in a local run directory."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys

from read_edn import EdnSet, Keyword, Map, Reference, Vector, read_value
from validate_message import MessageValidator


def field(message, name):
    return message[Keyword(name)]


def reference(source, kind):
    value = read_value(source)
    if not isinstance(value, Reference) or value.kind != kind:
        raise ValueError(f"Expected a {kind} reference")
    return value


def references(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, Reference):
            yield item
        elif isinstance(item, Map):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, (Vector, EdnSet)):
            pending.extend(item)


def check_requirements_reference(message, resolved):
    ref = field(message, "body").get(Keyword("requirements"))
    if ref is not None and field(resolved[ref], "type") != Keyword("requirements-approval"):
        raise ValueError(f"{ref.id}: :requirements must reference a :requirements-approval")


class Run:
    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.is_dir() or not re.fullmatch(r"[a-z][a-z0-9-]*", self.path.name):
            raise ValueError("Expected an existing run directory named with a valid run ID")
        self.validator = MessageValidator()

    def location(self, kind, object_id, revision):
        if kind == "message" and revision != 1:
            raise ValueError(f"message/{object_id}: expected revision 1")
        folder = self.path / (kind + "s")
        name = f"{object_id}.edn" if kind == "message" else f"{object_id}@{revision}"
        path = folder / name
        if folder.is_symlink() or path.is_symlink():
            raise ValueError(f"{path}: symlinks are not allowed in run storage")
        return path

    def message(self, data, object_id=None):
        message = read_value(data.decode("utf-8"))
        self.validator.validate(message)
        if field(message, "run") != self.path.name:
            raise ValueError("Message :run does not match the run directory")
        if object_id is not None and field(message, "id") != object_id:
            raise ValueError("Message :id does not match its reference")
        return message

    def resolve(self, refs):
        pending = list(refs)
        seen = {}
        while pending:
            ref = pending.pop()
            if ref in seen:
                continue
            path = self.location(ref.kind, ref.id, ref.revision)
            if not path.is_file():
                raise ValueError(f"{path}: missing run object or not a regular file")
            data = path.read_bytes()
            if sha256(data).hexdigest() != ref.digest:
                raise ValueError(f"{path}: digest mismatch")
            message = self.message(data, ref.id) if ref.kind == "message" else None
            seen[ref] = message
            if message is not None:
                pending.extend(references(message))
        for message in seen.values():
            if message is not None:
                check_requirements_reference(message, seen)
        return seen

    def seal(self, source, artifact=None, revision=None):
        data = Path(source).read_bytes()
        if artifact is None:
            if revision is not None:
                raise ValueError("--revision requires --artifact")
            message = self.message(data)
            check_requirements_reference(message, self.resolve(references(message)))
            kind, object_id, revision = "message", field(message, "id"), 1
        else:
            if not re.fullmatch(r"[a-z][a-z0-9-]*", artifact):
                raise ValueError("Invalid artifact ID")
            kind, object_id = "artifact", artifact
            revision = 1 if revision is None else revision
            if not 1 <= revision <= 2**63 - 1:
                raise ValueError("Artifact revision must be a positive signed 64-bit integer")
        path = self.location(kind, object_id, revision)
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as target:
            target.write(data)
        return f'#smurf/ref "{kind}/{object_id}@{revision}#{sha256(data).hexdigest()}"'

    def verify(self, ref, recipient, author=None, reply_to=None):
        message = self.resolve([ref])[ref]
        if recipient not in field(message, "to"):
            raise ValueError(f"Message :to does not include {recipient}")
        if author is not None and field(message, "from") != author:
            raise ValueError(f"Message :from is not {author}")
        if reply_to is not None and field(message, "in-reply-to") != reply_to:
            raise ValueError("Message :in-reply-to does not match the supplied reference")
        return self.location(ref.kind, ref.id, ref.revision)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    seal = commands.add_parser("seal", help="save original bytes once and print their reference")
    seal.add_argument("run")
    seal.add_argument("file")
    seal.add_argument("--artifact", metavar="ID")
    seal.add_argument("--revision", type=int)
    verify = commands.add_parser("verify", help="validate a message reference and print its path")
    forward = commands.add_parser("forward", help="validate and echo a reference for Brainy to relay")
    forward.add_argument("--by", choices=["brainy-smurf"], required=True)
    for command in (verify, forward):
        command.add_argument("run")
        command.add_argument("reference")
        command.add_argument("--to", required=True, dest="recipient")
        command.add_argument("--from", dest="author", required=command is forward)
        command.add_argument("--reply-to")
    args = parser.parse_args(argv)
    if args.command is None:
        parser.error("choose seal, verify or forward")
    try:
        run = Run(args.run)
        if args.command == "seal":
            print(run.seal(args.file, args.artifact, args.revision))
        else:
            ref = reference(args.reference, "message")
            reply_to = reference(args.reply_to, "message") if args.reply_to is not None else None
            path = run.verify(ref, args.recipient, args.author, reply_to)
            print(args.reference if args.command == "forward" else path)
    except (OSError, ValueError) as error:
        print(f"handoff: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
