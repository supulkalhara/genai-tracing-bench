"""Turn results/emission.json and backends/*.tsv into the LaTeX tables the paper inputs (results/tables/).

Run from bench/ with the tools venv (it re-reads the OpenInference captures for llm.token_count.*).
"""
import collections, json, pathlib
import otlp
from score_emission import truth_usage

R = pathlib.Path('results')
OUT = R / 'tables'
CFGS = ['openllmetry-default', 'openinference-default', 'openinference-genai', 'official-default', 'official-content']
TOKEN_WL = ['chat', 'stream', 'tools', 'agent_tool', 'handoff', 'tool_error']


def frac(a, b):
    return f'{a}/{b}' if b else '--'


def truth_input_tokens(cfg, w):
    return sum(u[0] for u in truth_usage(json.loads((R / 'truth' / cfg / f'{w}.json').read_text())))


def emission_rows():
    em = {c['config']: c for c in json.loads((R / 'emission.json').read_text())}
    rows = collections.OrderedDict()
    for cfg in CFGS:
        c, ws = em[cfg], em[cfg]['workloads']
        tot = lambda k: sum(ws[w][k] for w in ws)
        pair = lambda k: [sum(ws[w][k][i] for w in ws) for i in (0, 1)]
        col = {}
        col['Current keys'] = c['attribute_keys'].get('current', 0)
        col['Unregistered keys'] = c['attribute_keys'].get('unregistered', 0)
        col['GenAI-typed spans'] = frac(tot('typed_spans'), tot('spans'))
        col['\\quad expected kind'] = frac(*pair('kind_ok'))
        col['\\quad expected name'] = frac(*pair('span_names_ok'))
        col['\\quad required attributes'] = frac(*pair('required'))
        col['Status OK set'] = frac(tot('status_ok_set'), tot('spans'))
        forms = ws['chat']['content']
        col['Content (chat)'] = ('structured' if any('structured' in f for f in forms) else
                                         'JSON str.' if any('JSON string' in f for f in forms) else
                                         'vendor' if any('vendor' in f for f in forms) else 'none')
        sv = [v for w in ws for v in ws[w]['schema_valid']]
        col['\\quad schema-valid'] = frac(sum(sv), len(sv))
        # token totals: gen_ai.usage.input_tokens summed over all spans, against what the mock returned
        ok = sum(ws[w]['input_tokens_sum_all_spans'] == ws[w]['input_tokens_truth_sum'] for w in TOKEN_WL)
        if cfg == 'openinference-default':  # no gen_ai.usage.*: check its own llm.token_count.prompt instead
            ok = sum(sum(otlp.plain(s['attributes'].get('llm.token_count.prompt', ('int', 0)))
                         for s in otlp.spans(R / 'otlp' / cfg / w)) == truth_input_tokens(cfg, w) for w in TOKEN_WL)
            col['Token totals = mock'] = f'{ok}/{len(TOKEN_WL)}$^a$'
        else:
            col['Token totals = mock'] = f'{ok}/{len(TOKEN_WL)}'
        errs = [ws[w]['error'] for w in ('error', 'tool_error')]
        col['Failures: \\texttt{error.type}'] = frac(sum(e['error_type'] for e in errs), len(errs))
        col['Failures: span event$^b$'] = frac(sum(e['exception_event'] for e in errs), len(errs))
        col['Hand-off span'] = {'no hand-off span': 'none', 'own hand-off span, no target': 'no target',
                                'own hand-off span, target named': 'target',
                                'transfer span (v0.1.0 refinement)': 'transfer'}[ws['handoff']['handoff']]
        for k, v in col.items():
            rows.setdefault(k, []).append(str(v))
    return rows


def main():
    OUT.mkdir(exist_ok=True)
    rows = emission_rows()
    (OUT / 'emission.tex').write_text(''.join(f'{k} & ' + ' & '.join(v) + ' \\\\\n' for k, v in rows.items()))
    der = [l.split('\t') for l in pathlib.Path('backends/derived.tsv').read_text().splitlines() if l and not l.startswith(('#', 'backend\t'))]
    names = {'langfuse': 'Langfuse', 'mlflow': 'MLflow', 'opik': 'Opik', 'phoenix': 'Phoenix', 'signoz': 'SigNoz',
             'skywalking': 'SkyWalking', 'jaeger': 'Jaeger', 'openobserve': 'OpenObserve'}
    short = {'yes': 'yes', 'no': 'no', 'part': 'partly', 'n/a': '--', 'input.value': '\\texttt{input.value}',
             'OpenInference': '\\texttt{llm.*}', 'gen_ai.input.messages': '\\texttt{gen\\_ai}', 'both': 'both'}
    tab = collections.OrderedDict()
    for b, p, o, _ in der:
        tab.setdefault(b, {})[p] = short[o]
    (OUT / 'derived.tex').write_text(''.join(f'{names[b]} & ' + ' & '.join(v[p] for p in ('P1', 'P2', 'P3', 'P4', 'P5')) + ' \\\\\n'
                                             for b, v in tab.items()))
    ev = [l.split('\t') for l in pathlib.Path('backends/evidence.tsv').read_text().splitlines() if l and not l.startswith('#')]
    kinds = collections.Counter(r[3] for r in ev)
    per = collections.Counter(r[0] for r in ev)
    print('evidence rows:', len(ev), dict(kinds), dict(per))
    for k, v in rows.items():
        print(f'{k:40s}', v)


if __name__ == '__main__':
    main()
