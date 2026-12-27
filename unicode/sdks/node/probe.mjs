// What unit does the JavaScript OpenTelemetry SDK count an attribute length limit in?
//
// JavaScript strings are sequences of UTF-16 code units, so a limit applied with slice()
// counts code units, which equals code points only inside the basic multilingual plane.
//
//   node probe.mjs > ../../results/sdk-node.jsonl
import { readFileSync } from 'node:fs';
import { BasicTracerProvider, InMemorySpanExporter, SimpleSpanProcessor } from '@opentelemetry/sdk-trace-base';

const LIMITS = [32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048, 4096];
const corpus = process.argv[2] ?? '../../results/corpus.jsonl';
const texts = readFileSync(new URL(corpus, import.meta.url), 'utf8')
  .split('\n').filter(Boolean).map(JSON.parse);
process.stderr.write(`${texts.length} texts\n`);

const cp = s => [...s].length;                       // code points
const bytes = s => Buffer.byteLength(s, 'utf8');
const lone = s => /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(s);

const chunks = [];
for (const limit of LIMITS) {
  const exporter = new InMemorySpanExporter();
  const provider = new BasicTracerProvider({
    spanLimits: { attributeValueLengthLimit: limit },
    spanProcessors: [new SimpleSpanProcessor(exporter)],
  });
  const tracer = provider.getTracer('unicode-study');
  for (const r of texts) {
    const s = tracer.startSpan('chat');
    s.setAttribute('gen_ai.input.messages', r.text);
    s.end();
  }
  const spans = exporter.getFinishedSpans();
  for (let i = 0; i < spans.length; i++) {
    const r = texts[i];
    const kept = spans[i].attributes['gen_ai.input.messages'] ?? '';
    chunks.push(JSON.stringify({
      sdk: 'node', id: r.id, lang: r.lang, script: r.script, src: r.src, limit,
      src_units: r.text.length, src_cp: cp(r.text), src_bytes: bytes(r.text),
      kept_units: kept.length, kept_cp: cp(kept), kept_bytes: bytes(kept),
      exact: kept === r.text, lone_surrogate: lone(kept),
    }));
  }
  await provider.shutdown();
  process.stderr.write(`limit ${limit} done\n`);
}
process.stdout.write(chunks.join('\n') + '\n');
