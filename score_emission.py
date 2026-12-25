"""Score the captured OTLP of every configuration against the GenAI semantic conventions v0.1.0.

Reads results/otlp/<config>/<workload>/ and results/truth/, writes results/emission.json (one record per
configuration) and prints a summary. The registry comes from two pinned checkouts (see README):
  $TB_CACHE/registry/genai-v0.1.0    open-telemetry/semantic-conventions-genai, tag v0.1.0
  $TB_CACHE/registry/semconv-v1.45.0 open-telemetry/semantic-conventions, tag v1.45.0 (its declared dependency)
"""
import json, os, pathlib, re
import yaml, jsonschema
import otlp

REG = pathlib.Path(os.environ.get('TB_CACHE', pathlib.Path.home() / '.cache/tracing-bench')) / 'registry'
GENAI, CORE = REG / 'genai-v0.1.0/model', REG / 'semconv-v1.45.0/model'
R = pathlib.Path('results')
INFERENCE_OPS = {'chat', 'text_completion', 'generate_content'}
KINDS = {'gen_ai.client.inference': {'CLIENT'}, 'gen_ai.execute_tool': {'INTERNAL'},
         'gen_ai.client.invoke_agent': {'CLIENT'}, 'gen_ai.invoke_agent.internal': {'INTERNAL'}}
MARK_USER, MARK_TOOL = 'USER-MARK-3F', 'TOOL-MARK-9K'


def load_registry():
    """name -> 'current' | 'deprecated'. GenAI v0.1.0 definitions win over the core repository's copies."""
    reg = {}
    def walk(root, overwrite):
        for f in sorted(root.rglob('*.yaml')):
            doc = yaml.safe_load(f.read_text()) or {}
            items = list(doc.get('attributes') or [])
            for g in doc.get('groups') or []:
                items += [a for a in g.get('attributes') or [] if 'id' in a]
            for a in items:
                name = a.get('key') or a.get('id')
                if name and (overwrite or name not in reg):
                    reg[name] = 'deprecated' if a.get('deprecated') else 'current'
    walk(CORE, True)
    walk(GENAI, True)
    return reg


def load_span_types():
    """span type -> {'required': set, 'recommended': set}, resolving ref_groups in model/gen-ai."""
    groups, spans = {}, {}
    for f in (GENAI / 'gen-ai').glob('*.yaml'):
        doc = yaml.safe_load(f.read_text()) or {}
        for g in doc.get('attribute_groups') or []:
            groups[g['id']] = g.get('attributes') or []
        for s in doc.get('spans') or []:
            spans[s['type']] = s.get('attributes') or []
    def expand(attrs):
        for a in attrs:
            if 'ref_group' in a:
                yield from expand(groups.get(a['ref_group'], []))
            else:
                yield a
    out = {}
    for t, attrs in spans.items():
        req, rec = set(), set()
        for a in expand(attrs):
            lvl = a.get('requirement_level', 'recommended')
            if lvl == 'required':
                req.add(a['ref'])
            elif lvl == 'recommended':
                rec.add(a['ref'])
        out[t] = {'required': req, 'recommended': rec - req}
    return out


SCHEMA = {n: json.loads((GENAI / f'gen-ai/gen-ai-{n}.json').read_text()) for n in ('input-messages', 'output-messages')}


def span_type(s):
    op = otlp.plain(s['attributes'].get('gen_ai.operation.name', ('string', None)))
    if op in INFERENCE_OPS:
        return 'gen_ai.client.inference'
    if op == 'execute_tool':
        return 'gen_ai.execute_tool'
    if op and op.startswith('invoke_'):
        return 'gen_ai.client.invoke_agent' if s['kind'] == 'CLIENT' else 'gen_ai.invoke_agent.internal'
    return None


def truth_usage(t):
    """[(input, output)] per model call, as the mock reported it."""
    out = []
    for c in t['calls']:
        if 'stream_chunks' in c:
            u = [x['usage'] for x in c['stream_chunks'] if x.get('usage')][-1]
            out.append((u['prompt_tokens'], u['completion_tokens']))
        elif 'error' in c:
            continue
        elif 'prompt_tokens' in (c.get('usage') or {}):
            out.append((c['usage']['prompt_tokens'], c['usage']['completion_tokens']))
        else:
            out.append((c['usage']['input_tokens'], c['usage']['output_tokens']))
    return out


def content_placement(spans, logs):
    """Where the user prompt text shows up: list of tags."""
    tags = set()
    for s in spans:
        for k, tv in s['attributes'].items():
            if MARK_USER not in json.dumps(otlp.plain(tv), default=str):
                continue
            if k == 'gen_ai.input.messages':
                tags.add('gen_ai.input.messages (structured)' if tv[0] == 'array' else 'gen_ai.input.messages (JSON string)')
            elif k.startswith('gen_ai.'):
                tags.add(f'{k} (other gen_ai)')
            else:
                tags.add('vendor attributes (' + k.split('.')[0] + '.*)')
        for e in s['events']:
            if MARK_USER in json.dumps({k: otlp.plain(v) for k, v in e['attributes'].items()}, default=str):
                tags.add('span event')
    for l in logs:
        if MARK_USER in json.dumps([otlp.plain(l['body'])] + [otlp.plain(v) for v in l['attributes'].values()], default=str):
            tags.add('log-record event')
    return sorted(tags) or ['none']


def schema_valid(spans):
    """Do gen_ai.input/output.messages values (decoded if JSON strings) pass the v0.1.0 JSON schemas?"""
    res = []
    for s in spans:
        for k, n in (('gen_ai.input.messages', 'input-messages'), ('gen_ai.output.messages', 'output-messages')):
            if k in s['attributes']:
                tv = s['attributes'][k]
                v = otlp.plain(tv)
                if tv[0] == 'string':
                    try:
                        v = json.loads(v)
                    except ValueError:
                        res.append(False); continue
                try:
                    jsonschema.validate(v, SCHEMA[n]); res.append(True)
                except jsonschema.ValidationError:
                    res.append(False)
    return res


def score(cfg, reg, types):
    rec = {'config': cfg, 'workloads': {}}
    keys = {}
    for wd in sorted((R / 'otlp' / cfg).iterdir()):
        w = wd.name
        sp, lg = otlp.spans(wd), otlp.logs(wd)
        truth = json.loads((R / 'truth' / cfg / f'{w}.json').read_text())
        usage = truth_usage(truth)
        for s in sp:
            for k in s['attributes']:
                keys[k] = reg.get(k, 'unregistered')
        typed = [(s, span_type(s)) for s in sp]
        inf = [s for s, t in typed if t == 'gen_ai.client.inference']
        req_ok = rec_n = rec_have = req_n = 0
        for s, t in typed:
            if t in types:
                req_n += len(types[t]['required']); req_ok += len(types[t]['required'] & s['attributes'].keys())
                rec_n += len(types[t]['recommended']); rec_have += len(types[t]['recommended'] & s['attributes'].keys())
        def tok(s, k):
            return otlp.plain(s['attributes'][k]) if k in s['attributes'] else None
        inf_tokens = sorted((tok(s, 'gen_ai.usage.input_tokens'), tok(s, 'gen_ai.usage.output_tokens')) for s in inf)
        all_in = sum(tok(s, 'gen_ai.usage.input_tokens') or 0 for s in sp)
        names_ok = []
        for s, t in typed:
            a = {k: otlp.plain(v) for k, v in s['attributes'].items()}
            want = {'gen_ai.client.inference': f"{a.get('gen_ai.operation.name')} {a.get('gen_ai.request.model')}",
                    'gen_ai.invoke_agent.internal': f"{a.get('gen_ai.operation.name')} {a.get('gen_ai.agent.name')}",
                    'gen_ai.execute_tool': f"execute_tool {a.get('gen_ai.tool.name')}"}.get(t)
            if want:
                names_ok.append(s['name'] == want)
        handoff = None
        if w == 'handoff':
            # the workflow itself is named bench_handoff, so drop that name before looking for a hand-off span
            hs = [s for s in sp if any(t in s['name'].lower().replace('bench_handoff', '') for t in ('handoff', 'transfer'))]
            if any(otlp.plain(s['attributes'].get('gen_ai.transfer.target.name', ('s', None))) == 'billing_agent' for s in sp):
                handoff = 'transfer span (v0.1.0 refinement)'
            elif any('billing_agent' in s['name'] or 'billing_agent' in json.dumps({k: otlp.plain(v) for k, v in s['attributes'].items()}) for s in hs):
                handoff = 'own hand-off span, target named'
            elif hs:
                handoff = 'own hand-off span, no target'
            else:
                handoff = 'no hand-off span'
        err = None
        if w in ('error', 'tool_error'):
            tgt = [s for s in sp if s['status'] == 'ERROR' and (w == 'error' or 'flaky_lookup' in s['name'])]
            err = {'error_status': bool(tgt), 'error_type': any('error.type' in s['attributes'] for s in tgt),
                   'exception_event': any(e['name'] == 'exception' for s in tgt for e in s['events'])}
        rec['workloads'][w] = {
            'spans': len(sp), 'logs': len(lg), 'typed_spans': sum(1 for _, t in typed if t),
            'model_calls': len(usage) + sum(1 for c in truth['calls'] if 'error' in c), 'inference_spans': len(inf),
            'inference_client_kind': sum(1 for s in inf if s['kind'] == 'CLIENT'),
            # kinds the conformance project's genai_span_kind_unexpected policy accepts
            'kind_ok': [sum(1 for s, t in typed if t and s['kind'] in KINDS[t]), sum(1 for _, t in typed if t)],
            'error_type_without_error': sum(1 for s in sp if 'error.type' in s['attributes'] and s['status'] != 'ERROR'),
            'status_ok_set': sum(1 for s in sp if s['status'] == 'OK'),
            'required': [req_ok, req_n], 'recommended': [rec_have, rec_n],
            'span_names_ok': [sum(names_ok), len(names_ok)],
            'tokens_truth': sorted(usage), 'tokens_inference_spans': inf_tokens,
            'input_tokens_sum_all_spans': all_in, 'input_tokens_truth_sum': sum(u[0] for u in usage),
            'content': content_placement(sp, lg), 'schema_valid': schema_valid(sp),
            'schema_url': sorted({s['schema_url'] for s in sp}), 'handoff': handoff, 'error': err}
    c = {}
    for v in keys.values():
        c[v] = c.get(v, 0) + 1
    rec['attribute_keys'] = c
    rec['unregistered_keys'] = sorted(k for k, v in keys.items() if v != 'current')
    return rec


if __name__ == '__main__':
    reg, types = load_registry(), load_span_types()
    out = [score(d.name, reg, types) for d in sorted((R / 'otlp').iterdir()) if d.is_dir()]
    (R / 'emission.json').write_text(json.dumps(out, indent=1, default=list))
    for r in out:
        print(f"\n== {r['config']}  keys: {r['attribute_keys']}")
        for w, x in r['workloads'].items():
            print(f"  {w:10} spans={x['spans']:2} typed={x['typed_spans']:2} calls={x['model_calls']} inf={x['inference_spans']} "
                  f"client={x['inference_client_kind']} ok={x['status_ok_set']} kind={x['kind_ok']} etNoErr={x['error_type_without_error']} req={x['required']} rec={x['recommended']} "
                  f"names={x['span_names_ok']} tok={x['tokens_inference_spans']} truth={x['tokens_truth']} "
                  f"sumIn={x['input_tokens_sum_all_spans']}/{x['input_tokens_truth_sum']} content={x['content']} "
                  f"schema={x['schema_valid']} handoff={x['handoff']} err={x['error']}")
