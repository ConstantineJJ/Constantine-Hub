"""Non-executable structured readers. Null events are safe continuation boundaries."""

from __future__ import annotations

import configparser
import csv
import datetime
import math
import sys
from collections import deque
from decimal import Decimal

from .inspection import Failure, require
from .streams import blocks, lines


def normalized(value, depth=0):
    require(depth <= 64, "depth_limit")
    if isinstance(value, dict):
        require(all(isinstance(k, str) for k in value), "non_string_key")
        return {k: normalized(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [normalized(v, depth + 1) for v in value]
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        f = float(value)
        return f if math.isfinite(f) and Decimal(str(f)) == value else str(value)
    require(value is None or isinstance(value, (str, int, bool, float)), "unsupported_value")
    require(not isinstance(value, float) or math.isfinite(value), "non_finite")
    return value


def json_items(src):
    import ijson

    # Feed the decoder one block at a time; split only the root array into records.
    events = ijson.sendable_list()
    decoder = ijson.basic_parse_coro(events)
    first = True
    split = False
    depth = size = 0
    stack = []
    builder = None
    index = 0
    try:
        for chunk in blocks(src):
            decoder.send(chunk)
            for event, value in events:
                if first:
                    first = False
                    if event == "start_array":
                        split = True
                        continue
                if split and not depth and event == "end_array":
                    continue
                if builder is None:
                    builder = ijson.ObjectBuilder()
                size += len(value.encode("utf8")) if isinstance(value, str) else 8
                require(size <= src.options.record_bytes, "record_limit")
                if event.startswith("start_"):
                    depth += 1
                    require(depth <= 64, "depth_limit")
                    stack.append(set() if event == "start_map" else None)
                elif event == "map_key":
                    require(value not in stack[-1], "duplicate_key")
                    stack[-1].add(value)
                elif event.startswith("end_"):
                    depth -= 1
                    stack.pop()
                builder.event(event, value)
                if not depth:
                    index += 1
                    yield index, normalized(builder.value)
                    size = 0
                    builder = None
            events.clear()
            yield None
        decoder.close()
        for event, value in events:  # trailing number without a delimiter
            require(event == "number" and not depth and not split, "invalid_json")
            yield 1, normalized(value)
    except (ijson.JSONError, ValueError, OverflowError) as exc:
        raise Failure("invalid_json") from exc


def yaml_document(text):
    import yaml

    class Strict(yaml.SafeLoader):
        depth = 0
        nodes = 0

        def compose_node(self, parent, index):
            self.depth += 1
            self.nodes += 1
            require(self.depth <= 48 and self.nodes <= 50000, "structure_limit")
            require(not self.check_event(yaml.AliasEvent), "yaml_alias")
            node = super().compose_node(parent, index)
            self.depth -= 1
            require(
                node.tag
                in {
                    "tag:yaml.org,2002:" + tag
                    for tag in ("map", "seq", "str", "int", "bool", "float", "null", "timestamp")
                },
                "yaml_tag",
            )
            return node

        def construct_mapping(self, node, deep=False):
            mapping = super().construct_mapping(node, deep)
            require(len(mapping) == len(node.value), "duplicate_key")
            return mapping

    try:
        return yaml.load(text, Loader=Strict)
    except yaml.YAMLError as exc:
        raise Failure("invalid_yaml") from exc


def whole(src):
    require(src.size <= src.options.record_bytes, "document_limit")
    raw = src.read()
    src.decoded(len(raw))
    text = raw.decode("utf-8-sig")
    try:
        if src.format == "yaml":
            obj = yaml_document(text)
        elif src.format == "ini":
            ini = configparser.ConfigParser(interpolation=None, strict=True)
            ini.optionxform = str
            ini.read_string(text)
            obj = {k: dict(ini[k]) for k in ini if k != ini.default_section or ini.defaults()}
        else:
            if sys.version_info >= (3, 11):
                import tomllib
            else:
                import tomli as tomllib
            obj = tomllib.loads(text)
    except (ValueError, configparser.Error) as exc:
        raise Failure("invalid_" + src.format) from exc
    for i, record in enumerate(obj if isinstance(obj, list) else [obj], 1):
        yield i, normalized(record)


def delimited(src):
    def physical():
        for entry in lines(src):
            if entry is not None:
                n, raw = entry
                require(raw is not None, "record_limit")
                yield raw.decode("utf-8-sig" if n == 1 else "utf-8") + "\n"

    csv.field_size_limit(src.options.record_bytes)
    reader = csv.reader(physical(), delimiter="\t" if src.format == "tsv" else ",", strict=True)
    try:
        names = next(reader, None)
        require(
            names and all(names) and len(names) == len(set(names)) and len(names) <= 1024,
            "invalid_header",
        )
        for record in reader:
            require(len(record) == len(names), "column_count")
            require(
                sum(len(x.encode("utf8")) for x in record) <= src.options.record_bytes,
                "record_limit",
            )
            yield reader.line_num, dict(zip(names, record))
            if src.near_limit():
                yield None
    except csv.Error as exc:
        raise Failure("invalid_delimited") from exc


def xml_items(src):
    from xml.etree.ElementTree import ParseError

    from defusedxml.common import DefusedXmlException
    from defusedxml.ElementTree import DefusedXMLParser

    ready = deque()
    stack = []
    count = size = nodes = 0

    class Target:
        def start(self, tag, attrib):
            nonlocal size, nodes
            require(len(stack) < 48, "depth_limit")
            nodes += 1
            size += len(tag) + sum(len(k) + len(v) for k, v in attrib.items())
            require(nodes <= 50000 and size <= src.options.record_bytes, "record_limit")
            stack.append({"tag": tag, "attributes": dict(attrib), "text": [], "children": []})

        def data(self, value):
            nonlocal size
            if stack and (len(stack) > 1 or value.strip()):
                size += len(value.encode("utf8"))
                require(size <= src.options.record_bytes, "record_limit")
                stack[-1]["text"].append(value)

        def end(self, tag):
            nonlocal size, count, nodes
            node = stack.pop()
            node["text"] = "".join(node["text"])
            if len(stack) > 1:
                stack[-1]["children"].append(node)
            elif stack or not count:
                count += 1
                ready.append((count, node))
                size = nodes = 0

        def close(self):
            return None

    parser = DefusedXMLParser(
        target=Target(), forbid_dtd=True, forbid_entities=True, forbid_external=True
    )
    try:
        for chunk in blocks(src):
            parser.feed(chunk)
            while ready:
                yield ready.popleft()
            yield None
        parser.close()
        while ready:
            yield ready.popleft()
    except DefusedXmlException as exc:
        raise Failure("xml_forbidden") from exc
    except (ParseError, LookupError, ValueError) as exc:
        raise Failure("invalid_xml") from exc


READERS = {
    "json": json_items,
    "xml": xml_items,
    "csv": delimited,
    "tsv": delimited,
    "yaml": whole,
    "toml": whole,
    "ini": whole,
}
