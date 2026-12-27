// What happens to an unpaired surrogate on the wire?
import { BasicTracerProvider, InMemorySpanExporter, SimpleSpanProcessor } from '@opentelemetry/sdk-trace-base';
const text = '\u{1F469}\u200D\u{1F469}\u200D\u{1F467} '.repeat(10);   // family emoji + ZWJ
const exporter = new InMemorySpanExporter();
const provider = new BasicTracerProvider({ spanLimits: { attributeValueLengthLimit: 7 },
  spanProcessors: [new SimpleSpanProcessor(exporter)] });
const tracer = provider.getTracer('x');
const s = tracer.startSpan('chat');
s.setAttribute('gen_ai.input.messages', text);
s.end();
const kept = exporter.getFinishedSpans()[0].attributes['gen_ai.input.messages'];
const codes = [...kept].map(c => c.codePointAt(0).toString(16));
console.log('limit 7, kept UTF-16 units:', kept.length);
console.log('code points kept        :', codes.join(' '));
const lone = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(kept);
console.log('contains lone surrogate :', lone);
const utf8 = Buffer.from(kept, 'utf8');
console.log('as UTF-8 bytes          :', utf8.toString('hex'));
console.log('round-trips unchanged   :', utf8.toString('utf8') === kept);
console.log('round-tripped value     :', JSON.stringify(utf8.toString('utf8')));
await provider.shutdown();
