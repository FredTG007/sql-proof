"""Proof certificate rendering: a self-contained HTML page (inline CSS, no JS) + JSON."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

CSS = r"""
:root{--bg:#0a0f1e;--panel:#111833;--panel2:#0d1430;--ink:#e8ecf8;--muted:#98a2c3;--line:#273258;
--gold:#d8b46a;--gold2:#8a6d33;--pass:#34d399;--pass-bg:rgba(52,211,153,.12);--fail:#f87171;--fail-bg:rgba(248,113,113,.13);
--warn:#fbbf24;--warn-bg:rgba(251,191,36,.12);--na:#94a3b8;--code:#c7d2fe;--accent:#818cf8}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:radial-gradient(1200px 600px at 10% -10%,#1b2550 0%,transparent 60%),
radial-gradient(900px 500px at 110% 10%,#2a1b46 0%,transparent 55%),var(--bg);color:var(--ink);
font:15px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;padding:40px 20px 60px}
.cert{max-width:1240px;margin:0 auto;position:relative;background:linear-gradient(180deg,#121a38 0%,#0e1530 100%);
border:1px solid var(--gold2);border-radius:18px;padding:10px;box-shadow:0 30px 80px rgba(0,0,0,.55)}
.cert-inner{border:1px solid rgba(216,180,106,.35);border-radius:12px;padding:44px 48px 36px;position:relative;overflow:hidden}
.cert-inner:before{content:"";position:absolute;inset:0;pointer-events:none;
background:repeating-linear-gradient(45deg,rgba(216,180,106,.025) 0 2px,transparent 2px 14px)}
header{position:relative;padding-right:230px;min-height:190px}
.eyebrow{letter-spacing:.32em;text-transform:uppercase;font-size:12px;color:var(--gold);font-weight:600}
h1{font-family:Georgia,"Iowan Old Style","Times New Roman",serif;font-weight:500;font-size:42px;line-height:1.12;margin:10px 0 10px;
color:#f6f0e1;letter-spacing:.01em}
.sub{color:var(--muted);font-size:16px;margin:0}
.sub b{color:var(--ink);font-weight:600}
.files{margin-top:14px;font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--code)}
.files span{background:rgba(129,140,248,.1);border:1px solid rgba(129,140,248,.25);padding:3px 8px;border-radius:6px}
.arrow{color:var(--gold);margin:0 8px}
.stamp{position:absolute;top:0;right:6px;width:200px;height:200px;border-radius:50%;display:flex;align-items:center;justify-content:center;
flex-direction:column;transform:rotate(-12deg);border:6px double currentColor;text-align:center}
.stamp .big{font-family:Georgia,"Times New Roman",serif;font-size:54px;font-weight:700;letter-spacing:.08em;line-height:1}
.stamp .small{font-size:10.5px;letter-spacing:.24em;text-transform:uppercase;margin-top:8px;font-weight:700}
.stamp .tiny{font-size:9.5px;letter-spacing:.14em;margin-top:4px;opacity:.85}
.stamp.pass{color:var(--pass);background:radial-gradient(circle,rgba(52,211,153,.14),rgba(52,211,153,.03) 70%)}
.stamp.fail{color:var(--fail);background:radial-gradient(circle,rgba(248,113,113,.16),rgba(248,113,113,.03) 70%)}
.verdict-line{margin:26px 0 0;padding:16px 20px;border-radius:12px;font-size:16px;border:1px solid;display:flex;gap:14px;align-items:flex-start}
.verdict-line.pass{border-color:rgba(52,211,153,.4);background:var(--pass-bg)}
.verdict-line.fail{border-color:rgba(248,113,113,.45);background:var(--fail-bg)}
.verdict-line .dot{flex:0 0 12px;height:12px;border-radius:50%;margin-top:6px}
.pass .dot{background:var(--pass);box-shadow:0 0 12px var(--pass)}.fail .dot{background:var(--fail);box-shadow:0 0 12px var(--fail)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:22px 0 6px}
.tile{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tile .k{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.tile .v{font-size:24px;font-weight:650;margin-top:4px;font-variant-numeric:tabular-nums}
.tile .v small{font-size:13px;color:var(--muted);font-weight:500}
section{margin-top:38px;position:relative}
h2{font-family:Georgia,"Times New Roman",serif;font-weight:500;font-size:24px;margin:0 0 4px;color:#f6f0e1;display:flex;align-items:center;gap:12px}
h2 .n{font:600 11px ui-sans-serif,system-ui,sans-serif;letter-spacing:.2em;color:var(--gold);border:1px solid var(--gold2);border-radius:999px;padding:3px 9px}
.lead{color:var(--muted);margin:0 0 14px;font-size:14px}
.tablewrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px;background:var(--panel)}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);font-weight:600;background:rgba(255,255,255,.02)}
tr:last-child td{border-bottom:0}
td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.inv-name{font-weight:600}.inv-desc{color:var(--muted);font-size:12.5px;margin-top:2px}
.badge{display:inline-block;font:700 11px ui-sans-serif,system-ui,sans-serif;letter-spacing:.12em;padding:4px 10px;border-radius:999px;border:1px solid;white-space:nowrap}
.badge.PASS{color:var(--pass);background:var(--pass-bg);border-color:rgba(52,211,153,.45)}
.badge.FAIL{color:var(--fail);background:var(--fail-bg);border-color:rgba(248,113,113,.5)}
.badge.NA{color:var(--na);background:rgba(148,163,184,.1);border-color:rgba(148,163,184,.35)}
.badge.added{color:var(--pass);background:var(--pass-bg);border-color:rgba(52,211,153,.45)}
.badge.removed{color:var(--fail);background:var(--fail-bg);border-color:rgba(248,113,113,.5)}
.badge.changed{color:var(--warn);background:var(--warn-bg);border-color:rgba(251,191,36,.45)}
.ff{font-size:12.5px;color:var(--muted)}.ff b{color:var(--ink);font-weight:600}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;font-size:12.5px;color:var(--code)}
.explain{background:linear-gradient(180deg,rgba(248,113,113,.08),rgba(248,113,113,.03));border:1px solid rgba(248,113,113,.35);
border-left:4px solid var(--fail);border-radius:12px;padding:18px 22px;margin-bottom:20px}
.explain h3{margin:0 0 8px;font-size:13px;letter-spacing:.16em;text-transform:uppercase;color:var(--fail)}
.explain ol{margin:0;padding-left:20px}.explain li{margin:5px 0}
.explain li:first-child{font-weight:600}
.explain code{background:rgba(0,0,0,.25);padding:1px 5px;border-radius:4px}
.grid{display:flex;flex-wrap:wrap;gap:16px}.grid .card{flex:1 1 auto;min-width:240px;max-width:100%}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.card h4{margin:0;padding:10px 14px;font:600 13px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--gold);
border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:10px;background:rgba(216,180,106,.05)}
.card h4 span{color:var(--muted);font-family:ui-sans-serif,system-ui,sans-serif;font-weight:500}
.card table{font-size:13px}.card td,.card th{padding:7px 12px}
.card .scroll{overflow-x:auto}
.card th{text-transform:none;letter-spacing:.02em;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11.5px;color:var(--gold)}
.card td{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;white-space:pre}
.empty-t{padding:14px;color:var(--muted);font-style:italic;font-size:13px}
.null{color:#f0abfc;font-style:italic;font-weight:600}
.estr{color:var(--muted)}
.ws{color:var(--warn)}
tr.extra td{background:rgba(248,113,113,.16)}
tr.missing td{background:rgba(251,191,36,.14)}
td.mark{width:26px;text-align:center;font-weight:800;padding-left:8px;padding-right:0}
tr.extra td.mark{color:var(--fail)}tr.missing td.mark{color:var(--warn)}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12.5px;color:var(--muted);margin:10px 2px 0}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-1px;margin-right:6px}
.vs{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chip{background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px}
.chip b{color:var(--gold);margin-left:6px;font-variant-numeric:tabular-nums}
pre{margin:0;padding:14px 16px;overflow-x:auto;font:12.5px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:var(--code);white-space:pre-wrap;word-break:break-word}
dl.meta{display:grid;grid-template-columns:220px 1fr;margin:0;border:1px solid var(--line);border-radius:12px;overflow:hidden;background:var(--panel)}
dl.meta dt,dl.meta dd{margin:0;padding:9px 14px;border-bottom:1px solid var(--line);font-size:13.5px}
dl.meta dt{color:var(--muted);background:rgba(255,255,255,.02)}
dl.meta dd{word-break:break-all}
dl.meta dt:last-of-type,dl.meta dd:last-of-type{border-bottom:0}
.warnbox{margin-top:14px;padding:12px 16px;border-radius:10px;border:1px solid rgba(251,191,36,.4);background:var(--warn-bg);font-size:13.5px}
footer{margin-top:40px;padding-top:22px;border-top:1px solid rgba(216,180,106,.3);display:flex;gap:24px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.disclaimer{color:var(--muted);font-size:12.5px;max-width:760px}
.seal{display:flex;align-items:center;gap:14px}
.seal .ring{width:62px;height:62px;border-radius:50%;border:2px solid var(--gold);display:flex;align-items:center;justify-content:center;
font:700 11px Georgia,serif;color:var(--gold);letter-spacing:.06em;box-shadow:inset 0 0 0 5px rgba(216,180,106,.12)}
.seal .sig{font-family:Georgia,serif;font-style:italic;color:#f6f0e1;font-size:17px}
.seal .sig small{display:block;font:12px ui-monospace,monospace;color:var(--muted);font-style:normal}
@media (max-width:860px){body{padding:14px 8px}.cert-inner{padding:26px 18px}header{padding-right:0;min-height:0}
.stamp{position:relative;margin:0 auto 18px;width:160px;height:160px;right:auto}.stamp .big{font-size:42px}
h1{font-size:30px}.tiles{grid-template-columns:1fr 1fr}.vs{grid-template-columns:1fr}dl.meta{grid-template-columns:1fr}dl.meta dt{border-bottom:0;padding-bottom:0}}
@media print{body{background:#fff;color:#111;padding:0}.cert{box-shadow:none;border-color:#999;background:#fff}
.cert-inner:before{display:none}h1,h2,.seal .sig{color:#111}.tile,.tablewrap,.card,dl.meta,.chip{background:#fff;border-color:#bbb}
th,td,dl.meta dt,dl.meta dd{border-color:#ccc;color:#111}code,.mono,pre{color:#1e3a8a}.sub,.lead,.inv-desc,.ff,.disclaimer{color:#444}
section,.card,tr{break-inside:avoid}.explain{background:#fff5f5}}
"""


def _esc(s: Any) -> str:
    return escape(str(s), quote=True)


def cell(v: Any) -> str:
    if v is None:
        return '<span class="null">NULL</span>'
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        if v == "":
            return "<span class=\"estr\">''</span>"
        if v.strip() == "" or v != v.strip():
            vis = _esc(v).replace(" ", "<span class=\"ws\">␠</span>").replace("\t", "<span class=\"ws\">⇥</span>")
            return vis
        return _esc(v)
    return _esc(v)


def _rows_table(columns: list[str], rows: list[list], marks: list[str] | None = None) -> str:
    if not columns:
        return '<div class="empty-t">no columns</div>'
    head = "".join(f"<th>{_esc(c)}</th>" for c in columns)
    mark_head = "<th></th>" if marks is not None else ""
    if not rows:
        return f'<div class="scroll"><table><thead><tr>{mark_head}{head}</tr></thead></table></div><div class="empty-t">(0 rows)</div>'
    body = []
    for i, r in enumerate(rows):
        m = marks[i] if marks else ""
        cls = f' class="{m}"' if m else ""
        sym = {"extra": "+", "missing": "−"}.get(m, "")
        mk = f'<td class="mark">{sym}</td>' if marks is not None else ""
        body.append(f"<tr{cls}>{mk}" + "".join(f"<td>{cell(v)}</td>" for v in r) + "</tr>")
    return f"<div class=\"scroll\"><table><thead><tr>{mark_head}{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def _marks(rows: list[list], special: list[list], label: str) -> list[str]:
    pool = [json.dumps(r, sort_keys=True) for r in special]
    out = []
    for r in rows:
        k = json.dumps(r, sort_keys=True)
        if k in pool:
            pool.remove(k)
            out.append(label)
        else:
            out.append("")
    return out


def _inline_code(text: str) -> str:
    parts = _esc(text).split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


def render_html(cert: dict) -> str:
    v = cert["verdict"]
    vl = v.lower()
    meta, inputs = cert["metadata"], cert["inputs"]
    ce = cert.get("counterexample")
    invs = cert["invariants"]
    held = sum(1 for i in invs if i["status"] == "PASS")
    title = cert.get("title") or "SQL refactor verification"
    heading = "Certificate of Semantic Equivalence" if v == "PASS" else "Certificate of Non-Equivalence"
    oldp = Path(inputs["old"]["path"]).name if inputs["old"].get("path") else "old.sql"
    newp = Path(inputs["new"]["path"]).name if inputs["new"].get("path") else "new.sql"

    if v == "PASS":
        vtext = (f"<b>All 6 invariants held</b> on {meta['total_trials']} generated databases "
                 f"({meta['deterministic_trials']} deterministic adversarial + {meta['random_trials']} randomized, seed {meta['seed']}). "
                 f"No counterexample was found within this bound.")
    else:
        broken = [f"#{i['id']} {i['name']}" for i in invs if i["status"] == "FAIL"]
        vtext = (f"<b>The refactor is not equivalent.</b> Broken invariants: {_esc(', '.join(broken))}. "
                 f"A counterexample was shrunk to <b>{ce['minimal_rows']} row{'s' if ce['minimal_rows'] != 1 else ''}</b>." if ce else "")

    tiles = [
        ("Verdict", f'<span style="color:var(--{vl})">{v}</span>'),
        ("Invariants held", f"{held}<small> / 6</small>"),
        ("Databases tested", f"{meta['total_trials']}<small> ({meta['deterministic_trials']} adversarial)</small>"),
        ("Counterexample", f"{ce['minimal_rows']}<small> rows (from {ce['original_rows']})</small>" if ce else "none<small> found</small>"),
        ("Runtime", f"{meta['runtime_seconds']:.2f}<small> s</small>"),
        ("Seed", f"{meta['seed']}"),
    ]
    tiles_html = "".join(f'<div class="tile"><div class="k">{k}</div><div class="v">{val}</div></div>' for k, val in tiles)

    inv_rows = []
    for i in invs:
        st = i["status"]
        cls = "NA" if st == "N/A" else st
        ff = i.get("first_failure")
        if ff:
            ffh = (f'<div class="ff">first failure: <b>trial #{ff["trial"]}</b> · {_esc(ff["category"])}</div>'
                   f'<div class="ff">{_esc(ff["detail"])}</div>')
        elif st == "N/A":
            ffh = '<div class="ff">not applicable on any database (see warnings)</div>'
        else:
            ffh = '<div class="ff">held on every database</div>'
        inv_rows.append(
            f"<tr><td class=\"num\">{i['id']}</td><td><div class=\"inv-name\">{_esc(i['name'])}</div>"
            f"<div class=\"inv-desc\">{_esc(i['description'])}</div></td>"
            f"<td><span class=\"badge {cls}\">{st}</span></td>"
            f"<td class=\"num\">{i['trials_checked']}</td><td class=\"num\">{i['trials_failed']}</td><td>{ffh}</td></tr>")
    inv_table = ("<div class=\"tablewrap\"><table><thead><tr><th>#</th><th>Invariant</th><th>Status</th>"
                 "<th style=\"text-align:right\">Checked</th><th style=\"text-align:right\">Failed</th><th>Evidence</th></tr></thead>"
                 f"<tbody>{''.join(inv_rows)}</tbody></table></div>")

    sec = 1
    sections = []

    def add(title: str, lead: str, body: str) -> None:
        nonlocal sec
        sections.append(f'<section><h2><span class="n">§{sec}</span>{title}</h2>'
                        f'{f"<p class=lead>{lead}</p>" if lead else ""}{body}</section>')
        sec += 1

    add("Invariants", "Each invariant is evaluated on every generated database; trial counts exclude databases where it was not applicable.", inv_table)

    if ce:
        expl = "".join(f"<li>{_inline_code(line)}</li>" for line in ce.get("explanation", []))
        tables_html = []
        for t, td in ce["tables"].items():
            n = len(td["rows"])
            tables_html.append(f'<div class="card"><h4>{_esc(t)}<span>{n} row{"s" if n != 1 else ""}</span></h4>'
                               f'{_rows_table(td["columns"], td["rows"])}</div>')
        old_r, new_r = ce["old_result"], ce["new_result"]
        om = _marks(old_r["rows"], ce.get("missing_in_new", []), "missing")
        nm = _marks(new_r["rows"], ce.get("extra_in_new", []), "extra")
        oerr = f'<div class="empty-t">error: {_esc(old_r["error"])}</div>' if old_r.get("error") else ""
        nerr = f'<div class="empty-t">error: {_esc(new_r["error"])}</div>' if new_r.get("error") else ""
        no, nn = len(old_r["rows"]), len(new_r["rows"])
        vs = (f'<div class="vs"><div class="card"><h4>old result<span>{no} row{"s" if no != 1 else ""}</span></h4>'
              f'{oerr}{_rows_table(old_r["columns"], old_r["rows"], om)}</div>'
              f'<div class="card"><h4>new result<span>{nn} row{"s" if nn != 1 else ""}</span></h4>'
              f'{nerr}{_rows_table(new_r["columns"], new_r["rows"], nm)}</div></div>'
              '<div class="legend"><span><i class="sw" style="background:rgba(248,113,113,.5)"></i>+ extra row in new output</span>'
              '<span><i class="sw" style="background:rgba(251,191,36,.5)"></i>− old row missing from new output</span>'
              '<span><span class="null">NULL</span> SQL NULL</span><span><span class="ws">␠</span> significant whitespace</span></div>')
        src = ce["source_trial"]
        body = (f'<div class="explain"><h3>Why the refactor breaks</h3><ol>{expl}</ol></div>'
                f'<h3 style="margin:6px 0 10px;font-size:13px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)">Minimal input database</h3>'
                f'<div class="grid">{"".join(tables_html)}</div>'
                f'<h3 style="margin:22px 0 10px;font-size:13px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)">Query results on that database</h3>'
                f'{vs}')
        add("Minimal counterexample",
            f"Shrunk from trial #{src['trial']} ({_esc(src['category'])}, {ce['original_rows']} rows) to "
            f"{ce['minimal_rows']} rows by delta-debugging row removal and value simplification "
            f"({ce['shrink_predicate_calls']} re-executions), preserving failures of invariants "
            f"{', '.join('#' + str(x) for x in ce['target_invariants'])}.", body)

    diff = cert.get("clause_diff", [])
    if diff:
        drows = []
        for d in diff:
            note = f'<div class="ff" style="color:var(--warn)">⚠ {_esc(d["note"])}</div>' if d.get("note") else ""
            key = f'<div class="ff">{_esc(d["key"])}</div>' if d.get("key") else ""
            drows.append(f"<tr><td><b>{_esc(d['clause'])}</b>{key}</td><td><span class=\"badge {d['change']}\">{d['change'].upper()}</span></td>"
                         f"<td><code>{_esc(d['old']) if d['old'] is not None else '—'}</code></td>"
                         f"<td><code>{_esc(d['new']) if d['new'] is not None else '—'}</code>{note}</td></tr>")
        dbody = ("<div class=\"tablewrap\"><table><thead><tr><th>Clause</th><th>Change</th><th>Old</th><th>New</th></tr></thead>"
                 f"<tbody>{''.join(drows)}</tbody></table></div>")
    else:
        dbody = '<div class="tablewrap"><div class="empty-t">No clause-level differences detected.</div></div>'
    add("Clause-level diff", "Structural diff of the two queries parsed with sqlglot (CTEs, output columns, joins, predicates, grouping, subqueries, aggregates).", dbody)

    cov = cert.get("coverage", {})
    chips = "".join(f'<span class="chip">{_esc(k.replace("_", " "))}<b>{n}</b></span>' for k, n in cov.get("categories", {}).items())
    lits = cov.get("literals_mined", {})
    lit_bits = []
    for k in ("strings", "numbers", "dates"):
        vals = lits.get(k) or []
        if vals:
            lit_bits.append(f"<b>{k}:</b> " + ", ".join(f"<code>{_esc(repr(x) if k == 'strings' else x)}</code>" for x in vals))
    lit_html = f'<p class="lead" style="margin-top:14px">Literals mined from the SQL and injected into value pools (with case/whitespace variants): {" · ".join(lit_bits)}</p>' if lit_bits else ""
    add("Adversarial coverage", "Databases generated per edge-case category (0–6 rows per table; declared primary keys and NOT NULL respected, foreign keys deliberately not enforced).",
        f'<div class="chips">{chips}</div>{lit_html}')

    sql_body = (f'<div class="vs"><div class="card"><h4>{_esc(oldp)}<span>old</span></h4><pre>{_esc(inputs["old"]["sql"])}</pre></div>'
                f'<div class="card"><h4>{_esc(newp)}<span>new</span></h4><pre>{_esc(inputs["new"]["sql"])}</pre></div></div>')
    add("SQL under test", "Source as written (dbt <code>ref()</code>/<code>source()</code> are resolved to table names before execution).", sql_body)

    ev = meta["engine_versions"]
    grain = cert.get("grain", {})
    md = [
        ("Seed", meta["seed"]),
        ("Trials", f"{meta['total_trials']} total = {meta['deterministic_trials']} deterministic adversarial + {meta['random_trials']} randomized"
                   + (f" ({meta['skipped_trials']} skipped)" if meta.get("skipped_trials") else "")),
        ("Output grain", f"{', '.join(grain.get('columns') or []) or '—'} ({grain.get('source', '')})"),
        ("Execution engine", f"{meta['execution_engine']}, dialect {meta['dialect']}"),
        ("Engine versions", f"sql-proof {ev.get('sql-proof')} · duckdb {ev.get('duckdb')} · sqlglot {ev.get('sqlglot')} · Python {ev.get('python')}"),
        ("Constraints", f"primary keys enforced: {meta['constraints']['primary_keys_enforced']} · foreign keys enforced: {meta['constraints']['foreign_keys_enforced']}"),
        ("Runtime", f"{meta['runtime_seconds']:.3f} s"),
        ("Started (UTC)", meta["started_at"]),
        ("Platform", meta["platform"]),
        (f"SHA-256 {oldp}", inputs["old"]["sha256"]),
        (f"SHA-256 {newp}", inputs["new"]["sha256"]),
        ("SHA-256 schema.json", inputs["schema"].get("sha256") or "—"),
    ]
    dl = "".join(f"<dt>{_esc(k)}</dt><dd class=\"{'mono' if 'SHA' in k else ''}\">{_esc(val)}</dd>" for k, val in md)
    warns = "".join(f'<div class="warnbox">⚠ {_esc(w)}</div>' for w in cert.get("warnings", []))
    add("Run metadata", "", f'<dl class="meta">{dl}</dl>{warns}')

    seal_id = inputs["old"]["sha256"][:6] + "·" + inputs["new"]["sha256"][:6]
    stamp = (f'<div class="stamp {vl}"><div class="big">{v}</div><div class="small">{"equivalent" if v == "PASS" else "not equivalent"}</div>'
             f'<div class="tiny">{held}/6 INVARIANTS · {meta["total_trials"]} DBs</div></div>')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>{_esc(v)} · {_esc(title)} · sql-proof certificate</title>
<style>{CSS}</style>
</head>
<body>
<main class="cert"><div class="cert-inner">
<header>
{stamp}
<div class="eyebrow">sql-proof · proof-driven refactor verification</div>
<h1>{heading}</h1>
<p class="sub"><b>{_esc(title)}</b></p>
<div class="files"><span>{_esc(oldp)}</span><span class="arrow">→</span><span>{_esc(newp)}</span></div>
</header>
<div class="verdict-line {vl}"><span class="dot"></span><div>{vtext}</div></div>
<div class="tiles">{tiles_html}</div>
{''.join(sections)}
<footer>
<p class="disclaimer"><b>What this certifies.</b> {_esc(cert['method'])}</p>
<div class="seal"><div class="ring">PDD</div><div class="sig">Verified by sql-proof<small>v{_esc(cert['tool']['version'])} · {_esc(seal_id)}</small></div></div>
</footer>
</div></main>
</body>
</html>
"""


def write_certificate(cert: dict, out_dir: str | Path, stem: str = "proof_certificate") -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jp = out / f"{stem}.json"
    hp = out / f"{stem}.html"
    jp.write_text(json.dumps(cert, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    hp.write_text(render_html(cert), encoding="utf-8")
    return hp, jp
