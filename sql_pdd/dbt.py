"""Minimal dbt/Jinja resolution: ref() and source() become plain table names."""

from __future__ import annotations

import re


class TemplateError(ValueError):
    pass


_STR = r"""\s*(?:'([^']*)'|"([^"]*)")\s*"""
_REF = re.compile(r"\{\{\s*ref\s*\(" + _STR + r"(?:," + _STR + r")?(?:,[^)]*)?\)\s*\}\}")
_SOURCE = re.compile(r"\{\{\s*source\s*\(" + _STR + r"," + _STR + r"\)\s*\}\}")
_CONFIG = re.compile(r"\{\{\s*config\s*\(.*?\)\s*\}\}", re.S)
_COMMENT = re.compile(r"\{#.*?#\}", re.S)


def _pick(a: str | None, b: str | None) -> str:
    return a if a is not None else (b or "")


def resolve_jinja(sql: str, source_style: str = "table") -> str:
    """Resolve dbt Jinja in *sql*.

    ``{{ ref('x') }}`` and ``{{ ref('pkg', 'x') }}`` -> ``x``;
    ``{{ source('src', 'tbl') }}`` -> ``tbl`` (or ``src_tbl`` when
    ``source_style='prefixed'``). ``{{ config(...) }}`` and ``{# #}``
    comments are removed. Any other Jinja raises :class:`TemplateError`.
    """

    def ref_sub(m: re.Match) -> str:
        first = _pick(m.group(1), m.group(2))
        second = m.group(3) if m.group(3) is not None else m.group(4)
        return second if second else first

    def source_sub(m: re.Match) -> str:
        src = _pick(m.group(1), m.group(2))
        tbl = _pick(m.group(3), m.group(4))
        return f"{src}_{tbl}" if source_style == "prefixed" else tbl

    out = _COMMENT.sub("", sql)
    out = _CONFIG.sub("", out)
    out = _REF.sub(ref_sub, out)
    out = _SOURCE.sub(source_sub, out)
    leftover = re.search(r"\{\{.*?\}\}|\{%.*?%\}", out, re.S)
    if leftover:
        raise TemplateError(f"unsupported Jinja construct: {leftover.group(0)[:60]!r} (only ref(), source(), config() are resolved)")
    return out.strip().rstrip(";").strip()
