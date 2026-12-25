"""Decode stored OTLP/HTTP protobuf payloads into plain dicts.

Attribute values keep their OTLP type: ('string', 'x'), ('int', 3), ('kvlist', {...}), ('array', [...]) and so on,
because whether a backend keeps a structured value or flattens it is one of the things measured.
"""
import pathlib
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest

KINDS = {0: 'UNSPECIFIED', 1: 'INTERNAL', 2: 'SERVER', 3: 'CLIENT', 4: 'PRODUCER', 5: 'CONSUMER'}
STATUS = {0: 'UNSET', 1: 'OK', 2: 'ERROR'}


def value(v):
    """OTLP AnyValue -> (type, python value)."""
    k = v.WhichOneof('value')
    if k is None:
        return ('empty', None)
    x = getattr(v, k)
    if k == 'kvlist_value':
        return ('kvlist', {kv.key: value(kv.value) for kv in x.values})
    if k == 'array_value':
        return ('array', [value(e) for e in x.values])
    return (k.removesuffix('_value'), x)


def plain(tv):
    """(type, value) -> plain python value (structures unwrapped)."""
    t, x = tv
    if t == 'kvlist':
        return {k: plain(v) for k, v in x.items()}
    if t == 'array':
        return [plain(e) for e in x]
    return x


def attrs(kvs):
    return {kv.key: value(kv.value) for kv in kvs}


def spans(run_dir):
    out = []
    for f in sorted(pathlib.Path(run_dir).glob('traces-*.pb')):
        req = ExportTraceServiceRequest.FromString(f.read_bytes())
        for rs in req.resource_spans:
            for ss in rs.scope_spans:
                for s in ss.spans:
                    out.append({
                        'trace_id': s.trace_id.hex(), 'span_id': s.span_id.hex(),
                        'parent_id': s.parent_span_id.hex() or None, 'name': s.name, 'kind': KINDS[s.kind],
                        'start': s.start_time_unix_nano, 'end': s.end_time_unix_nano,
                        'status': STATUS[s.status.code], 'status_message': s.status.message,
                        'scope': ss.scope.name, 'scope_version': ss.scope.version, 'schema_url': ss.schema_url,
                        'attributes': attrs(s.attributes),
                        'events': [{'name': e.name, 'attributes': attrs(e.attributes)} for e in s.events],
                        'resource': attrs(rs.resource.attributes)})
    return out


def logs(run_dir):
    out = []
    for f in sorted(pathlib.Path(run_dir).glob('logs-*.pb')):
        req = ExportLogsServiceRequest.FromString(f.read_bytes())
        for rl in req.resource_logs:
            for sl in rl.scope_logs:
                for r in sl.log_records:
                    out.append({'event_name': r.event_name, 'trace_id': r.trace_id.hex(), 'span_id': r.span_id.hex(),
                                'body': value(r.body), 'attributes': attrs(r.attributes), 'scope': sl.scope.name})
    return out


if __name__ == '__main__':
    import json, sys
    d = sys.argv[1]
    print(json.dumps({'spans': spans(d), 'logs': logs(d)}, indent=1, default=str))
