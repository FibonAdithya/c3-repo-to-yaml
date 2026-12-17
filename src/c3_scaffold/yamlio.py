"""Read and write c3 YAML without damaging the key `on`.

PyYAML follows YAML 1.1, where the bare words `on`, `off`, `yes` and `no` are booleans. c3 files use `on:` as a key
(for example in a rule), so the loader here accepts only `true` and `false` as booleans. The dumper keeps PyYAML's own
quoting, which writes the string `on` as `'on'`, so that readers that follow YAML 1.1 still see a string.
"""
import re
from typing import Any

import yaml


class _Loader(yaml.SafeLoader):
    pass


# Same table as SafeLoader, but the boolean resolver only matches `true` and `false`.
_Loader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$"), list("tf"))


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_Dumper.add_representer(str, _str_representer)


def load_all(text: str) -> list[dict]:
    return list(yaml.load_all(text, Loader=_Loader))


def dump_all(docs: list[dict], header: str = "") -> str:
    body = yaml.dump_all(
        docs, Dumper=_Dumper, sort_keys=False, default_flow_style=False, allow_unicode=True, width=1000,
    )
    return header + body


def load_one(text: str) -> Any:
    return yaml.load(text, Loader=_Loader)
