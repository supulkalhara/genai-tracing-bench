"""Cross-check score_emission.py with OpenTelemetry Weaver's live-check.

Replays every stored OTLP payload unchanged, over gRPC, into a fresh `weaver registry live-check` per configuration
and workload. Registry: GenAI conventions v0.1.0. Policies, finding filters and coverage model: the conformance
project's GenAI domain at the commit v0.1.0 pins, assembled the way its runner assembles them.
Runs twice: with the policies as pinned, and with PATCHES, three small corrections without which three of the pinned
policies' rules cannot apply to registry v0.1.0 (upstream rewrote that policy file on 21 Dec 2026, for Weaver 0.30).
Writes results/weaver/<config>/<workload>.json (raw reports, pinned policies), results/weaver.json (all findings, both
policy sets) and results/weaver-agreement.tsv (violation counts next to score_emission.py's).

    WEAVER=/path/to/weaver python weaver_check.py
"""
import collections, json, os, pathlib, shutil, socket, subprocess, time, urllib.request
import grpc

CACHE = pathlib.Path(os.environ.get('TB_CACHE', pathlib.Path.home() / '.cache/tracing-bench'))
WEAVER = os.environ.get('WEAVER', str(CACHE / 'bin/weaver-v0.28.0/unpacked/weaver-aarch64-apple-darwin/weaver'))
REG = CACHE / 'registry'
TOOLS = REG / 'conformance-00c0e86/tools'
RUNNER = TOOLS / 'runner/src/opentelemetry/conformance'
DOMAIN = TOOLS / 'gen-ai/runner/src/genai_conformance'
STAGE = CACHE / 'weaver-stage'
R = pathlib.Path('results')
EXPORT = {'traces': '/opentelemetry.proto.collector.trace.v1.TraceService/Export',
          'logs': '/opentelemetry.proto.collector.logs.v1.LogsService/Export',
          'metrics': '/opentelemetry.proto.collector.metrics.v1.MetricsService/Export'}

PATCHES = [
    # a partial object, so `some op in` yields `true` and genai_span_kind_unexpected never fires
    ('_known_operation_names[op] if {', '_known_operation_names contains op if {'),
    # v0.1.0 replaced gen_ai.workflow.name with gen_ai.agent.name
    ('"gen_ai.workflow.name"', '"gen_ai.agent.name"'),
    # v0.1.0 names the type gen_ai.execute_tool, without the .internal suffix the generic rule looks for
    ('_level_expected(level, _) if {', '_matching_span_type(op, "internal", "gen_ai.execute_tool") if op in _tool_ops\n\n_level_expected(level, _) if {'),
]


def stage():
    """Local copies of the registry (dependency pointed at the local v1.45.0 checkout), policies, config, advice data."""
    shutil.rmtree(STAGE, ignore_errors=True)
    model, policies, data = STAGE / 'model', STAGE / 'policies', STAGE / 'data'
    shutil.copytree(REG / 'genai-v0.1.0/model', model)
    remote = 'https://github.com/open-telemetry/semantic-conventions.git@v1.45.0[model]'
    manifests = [m for m in model.rglob('*manifest.yaml') if remote in m.read_text()]
    assert len(manifests) == 1, manifests
    manifests[0].write_text(manifests[0].read_text().replace(remote, str(REG / 'semconv-v1.45.0/model')))
    policies.mkdir(); data.mkdir()
    for d in (RUNNER / 'policies', DOMAIN / 'policies'):
        for f in d.glob('*.rego'):
            shutil.copy(f, policies)
    shutil.copytree(policies, STAGE / 'policies-patched')
    rego = STAGE / 'policies-patched/genai_span_validation.rego'
    text = rego.read_text()
    for old, new in PATCHES:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    rego.write_text(text)
    (STAGE / 'weaver.toml').write_text((RUNNER / 'weaver-defaults.toml').read_text() + (DOMAIN / 'weaver.toml').read_text())
    for f in (model / 'gen-ai').glob('*.json'):  # same $ref rewrite as the conformance runner
        (data / f.name).write_text(f.read_text().replace('"$ref": "http://json-schema.org/draft-07/schema#"', '"type": "object"'))
    subprocess.run([WEAVER, 'registry', 'generate', '--quiet', '--v2', '--registry', str(model), '--templates',
                    str(RUNNER / 'weaver-templates'), 'coverage-model', str(STAGE / 'cov')], check=True, cwd=STAGE, capture_output=True)
    shutil.copy(STAGE / 'cov/coverage-model.json', data)


def free_ports(n):
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(('127.0.0.1', 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


def http(method, port, path):
    with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}{path}', method=method), timeout=60) as r:
        return r.read()


def live_check(payloads, policies='policies'):
    otlp, admin = free_ports(2)
    p = subprocess.Popen([WEAVER, 'registry', 'live-check', '--registry', str(STAGE / 'model'), '--config', str(STAGE / 'weaver.toml'),
                          '--advice-policies', str(STAGE / policies), '--advice-data', str(STAGE / 'data/*.json'),
                          '--otlp-grpc-address', '127.0.0.1', f'--otlp-grpc-port={otlp}', f'--admin-port={admin}',
                          '--inactivity-timeout=120', '--output=http', '--format=json'],
                         cwd=STAGE, stdout=subprocess.DEVNULL, stderr=(STAGE / 'weaver.log').open('w'))
    try:
        for _ in range(600):
            if p.poll() is not None:
                raise RuntimeError((STAGE / 'weaver.log').read_text()[-3000:])
            try:
                http('GET', admin, '/health'); break
            except OSError:
                time.sleep(0.1)
        with grpc.insecure_channel(f'127.0.0.1:{otlp}') as ch:
            for f in payloads:
                ch.unary_unary(EXPORT[f.name.split('-')[0]])(f.read_bytes(), timeout=30)
        http('POST', admin, '/stop')
        report = json.loads(http('GET', admin, '/report'))
        http('POST', admin, '/shutdown')
        p.wait(30)
        return report
    finally:
        if p.poll() is None:
            p.kill()


def findings(node):
    """Every advice object anywhere in the report."""
    if isinstance(node, dict):
        yield from (node.get('live_check_result') or {}).get('all_advice') or []
        for v in node.values():
            yield from findings(v)
    elif isinstance(node, list):
        for v in node:
            yield from findings(v)


def summarise(rep):
    c = collections.Counter((a['level'], a['id'], a.get('signal_type'), a.get('signal_name'),
                             json.dumps(a.get('context'), sort_keys=True), a['message']) for a in findings(rep))
    return [dict(zip(('level', 'id', 'signal_type', 'signal_name', 'context', 'message'), k), count=n) for k, n in sorted(c.items(), key=str)]


def agreement(out):
    """check, policy set, config, Weaver's violation count, the scorer's count of the same thing."""
    required = {a for m in [json.loads((STAGE / 'data/coverage-model.json').read_text())['spans']]
                for t in ('gen_ai.client.inference', 'gen_ai.invoke_agent.internal', 'gen_ai.execute_tool')
                for a, lvl in m[t]['attributes'].items() if lvl == 'required'}
    rows = []
    for r in json.loads((R / 'emission.json').read_text()):
        ws, cfg = r['workloads'].values(), r['config']
        short = lambda k: sum(w[k][1] - w[k][0] for w in ws)
        mine = {'unregistered span attribute keys': len(r['unregistered_keys']), 'status OK set': sum(w['status_ok_set'] for w in ws),
                'error.type missing on failure': sum(not w['error']['error_type'] for w in ws if w['error']),
                'unexpected span name': short('span_names_ok'), 'unexpected span kind': short('kind_ok'),
                'required attribute missing': short('required'), 'invalid message content': sum(not v for w in ws for v in w['schema_valid'])}
        for variant in ('pinned', 'patched'):
            fs = [f for w in out[variant][cfg].values() for f in w if f['level'] == 'violation' and f['signal_type'] in ('span', None)]
            n = lambda i, ok=lambda c: True: sum(f['count'] for f in fs if f['id'] == i and ok(json.loads(f['context']) or {}))
            theirs = {'unregistered span attribute keys': len({f['context'] for f in fs if f['id'] == 'missing_attribute'} - {json.dumps({'attribute_key': 'exception.escaped'})}),
                      'status OK set': n('span_status_ok_set_by_instrumentation'), 'error.type missing on failure': n('error_type_missing_on_error'),
                      'unexpected span name': n('genai_span_name_format'), 'unexpected span kind': n('genai_span_kind_unexpected'),
                      'required attribute missing': n('genai_expected_attribute_missing', lambda c: c['missing_attribute'] in required),
                      'invalid message content': n('genai_content_schema', lambda c: c['attribute'] in ('gen_ai.input.messages', 'gen_ai.output.messages'))}
            rows += [(k, variant, cfg, theirs[k], mine[k]) for k in mine]
    return sorted(rows)


if __name__ == '__main__':
    stage()
    out = {'pinned': {}, 'patched': {}}
    for cfg in sorted((R / 'otlp').iterdir()):
        for w in sorted(cfg.iterdir()):
            payloads = sorted(w.glob('*.pb'))
            rep = live_check(payloads)
            dst = R / 'weaver' / cfg.name / f'{w.name}.json'
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(json.dumps(rep, indent=1))
            out['pinned'].setdefault(cfg.name, {})[w.name] = summarise(rep)
            out['patched'].setdefault(cfg.name, {})[w.name] = summarise(live_check(payloads, 'policies-patched'))
    (R / 'weaver.json').write_text(json.dumps(out, indent=1))
    rows = agreement(out)
    (R / 'weaver-agreement.tsv').write_text('check\tpolicies\tconfig\tweaver\tscorer\n' + ''.join('\t'.join(map(str, r)) + '\n' for r in rows))
    for r in rows:
        print('  ' if r[3] == r[4] else '!!', *r)
