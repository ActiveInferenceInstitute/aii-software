"""Observe physical container declarations. Never resolve tags or follow includes."""

import re
from collections.abc import Iterator
from hashlib import sha256

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

DOCKER = re.compile(r"(?:Dockerfile(?:[.][\w-]+)*|[\w.-]+[.]Dockerfile)")
COMPOSE = re.compile(r"(?:docker-)?compose(?:[.][\w-]+)*[.]ya?ml")
FROM = re.compile(
    r"FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+([a-z][a-z0-9._-]*))?", re.IGNORECASE | re.ASCII
)
PART = r"[a-z0-9]+(?:(?:[.]|__?|-+)[a-z0-9]+)*"
HOST_LABEL = r"[a-z0-9]+(?:-+[a-z0-9]+)*"
HOST = rf"{HOST_LABEL}(?:[.]{HOST_LABEL})*(?::[0-9]+)?"
IMAGE = re.compile(
    rf"(?:{HOST}/)?{PART}(?:/{PART})*"
    r"(?::(?P<tag>[\w][\w.-]{0,127}))?(?:@sha256:(?P<digest>[a-f0-9]{64}))?",
    re.ASCII,
)


def unsupported(line: int, reason: str) -> dict:
    return {"kind": "unsupported", "line": line, "reason": reason}


def reference(value: str, line: int) -> dict:
    """Keep the source location and an opaque comparison key, never the registry or tag."""
    if "$" in value:
        return {
            "kind": "dynamic",
            "form": "interpolated",
            "line": line,
            "reason": "image-interpolation",
        }
    match = IMAGE.fullmatch(value) if len(value) <= 512 else None
    if not match:
        return unsupported(line, "image-format")
    form = "tag" if match["tag"] else "untagged"
    record = {
        "kind": "container",
        "line": line,
        "reference_sha256": sha256(value.encode()).hexdigest(),
    }
    if match["digest"]:
        form = "tag-digest" if match["tag"] else "digest"
        record["image_sha256"] = match["digest"]
    return {**record, "form": form}


def dockerfile(text: str) -> Iterator[dict]:
    stages: dict[str, int] = {}
    continued = found = False
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if re.match(r"#\s*escape\s*=\s*`", line, re.IGNORECASE):
            yield unsupported(n, "docker-escape")
            return
        if not line or line.startswith("#"):
            continue
        # Never treat a line in a shell program as a base declaration.
        if "<<" in line:
            yield unsupported(n, "docker-heredoc")
            return
        skip = continued
        continued = line.endswith("\\")
        if skip or line.split(None, 1)[0].upper() != "FROM":
            continue
        match = FROM.fullmatch(line)
        if continued or not match:
            yield unsupported(n, "docker-from")
            return
        found = True
        base, alias = match.groups()
        key = base.lower()
        if alias:
            alias = alias.lower()
            if alias == "scratch" or alias in stages:
                yield unsupported(n, "docker-stage")
                return
        if key == "scratch":
            row = {"line": n, "kind": "container", "form": "scratch"}
        elif key in stages:
            row = {"line": n, "kind": "container", "form": "stage", "stage_line": stages[key]}
        else:
            row = reference(base, n)
        yield {"role": "base", **row}
        if alias:
            stages[alias] = n
    if not found:
        yield unsupported(1, "docker-no-base")


class UnsupportedYAML(Exception):
    """An indirect reference or a document outside the supported subset."""

    def __init__(self, line: int, reason: str = "compose-alias"):
        self.line = line
        self.reason = reason


def mapping(node: Node) -> dict[str, tuple[int, Node]]:
    if not isinstance(node, MappingNode):
        raise TypeError
    fields: dict[str, tuple[int, Node]] = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or not key.value or key.value in fields:
            raise ValueError
        fields[key.value] = (key.start_mark.line + 1, value)
    return fields


def document(text: str) -> Node:
    # BaseLoader composes nodes without constructing tagged objects. Inspect
    # every mapping, including unused build arguments, before emitting rows.
    try:
        # Reject indirect references and oversized node graphs before allocation.
        for count, event in enumerate(yaml.parse(text, Loader=yaml.BaseLoader), 1):
            if event.start_mark is None:
                raise ValueError
            if count > 20_000:
                raise UnsupportedYAML(event.start_mark.line + 1, "compose-budget")
            if isinstance(event, yaml.AliasEvent):
                raise UnsupportedYAML(event.start_mark.line + 1)
        root = yaml.compose(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        raise ValueError from None
    if root is None:
        raise ValueError
    stack = [root]
    while stack:
        node = stack.pop()
        if node.tag not in {
            "tag:yaml.org,2002:map",
            "tag:yaml.org,2002:seq",
            "tag:yaml.org,2002:str",
        }:
            raise ValueError
        if isinstance(node, MappingNode):
            fields = mapping(node)
            if "<<" in fields:
                raise UnsupportedYAML(fields["<<"][0])
            for key, value in node.value:
                stack.extend([key, value])
        elif isinstance(node, SequenceNode):
            stack.extend(node.value)
    return root


def compose(text: str) -> Iterator[dict]:
    try:
        config = mapping(document(text))
    except UnsupportedYAML as error:
        yield unsupported(error.line, error.reason)
        return
    if "include" in config:
        yield unsupported(config["include"][0], "compose-include")
    if "services" not in config:
        yield unsupported(1, "compose-no-services")
        return
    services = mapping(config["services"][1])
    for ordinal, (line, service) in enumerate(services.values(), 1):
        fields = mapping(service)
        if "extends" in fields:
            yield {"service": ordinal, **unsupported(fields["extends"][0], "compose-extends")}
        if not (fields.keys() & {"image", "build"}):
            yield {"service": ordinal, **unsupported(line, "compose-no-image-or-build")}
        for role in ("image", "build"):
            if role not in fields:
                continue
            number, node = fields[role]
            if (
                isinstance(node, ScalarNode)
                and node.style is None
                and node.value.lower() in {"null", "true", "false", "~"}
            ):
                row = unsupported(number, "compose-" + role)
            elif role == "build" and (
                isinstance(node, MappingNode) or isinstance(node, ScalarNode) and node.value.strip()
            ):
                row = {"kind": "container", "line": number, "form": "build"}
            elif role == "image" and isinstance(node, ScalarNode):
                row = reference(node.value, number)
            else:
                row = unsupported(number, "compose-" + role)
            yield {"service": ordinal, "role": role, **row}
