"""One scripted workload, traced by one instrumentation library, exported as OTLP/HTTP.

    python workloads.py FAMILY WORKLOAD TRUTH_JSON

FAMILY    openllmetry | openinference | official | official-legacy | none
WORKLOAD  chat | stream | tools | error          (OpenAI Python SDK, Chat Completions)
          agent_tool | handoff | tool_error      (OpenAI Agents SDK)

The OTLP endpoint, the mock server URL (OPENAI_BASE_URL) and each library's own switches come from the environment.
What the mock returned (model, ids, token counts, text, tool calls) is written to TRUTH_JSON: it is the ground truth
the backends are later scored against.
"""
import json, sys

from opentelemetry import trace, logs
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter

FAMILY, WORKLOAD, TRUTH = sys.argv[1:4]
AGENT_WORKLOADS = {'agent_tool', 'handoff', 'tool_error'}
MODEL = 'gpt-4o-mini'
SYSTEM = 'You are a support assistant for the tracing benchmark. [SYS-MARK-7Q]'
USER = 'What is the weather in Lisbon today? [USER-MARK-3F]'

resource = Resource.create({'service.name': 'tracing-bench'})
tp = TracerProvider(resource=resource)
tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(tp)
lp = LoggerProvider(resource=resource)
lp.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
logs.set_logger_provider(lp)

truth = {'family': FAMILY, 'workload': WORKLOAD, 'calls': []}

if WORKLOAD in AGENT_WORKLOADS:
    import agents
    agents.set_trace_processors([])  # drop the SDK's default exporter to api.openai.com, for every family alike
    inst = {'openllmetry': 'opentelemetry.instrumentation.openai_agents',
            'openinference': 'openinference.instrumentation.openai_agents',
            'official': 'opentelemetry.instrumentation.genai.openai_agents'}.get(FAMILY)
    if inst:
        __import__(inst, fromlist=['x']).OpenAIAgentsInstrumentor().instrument(tracer_provider=tp)
else:
    inst = {'openllmetry': 'opentelemetry.instrumentation.openai',
            'openinference': 'openinference.instrumentation.openai',
            'official': 'opentelemetry.instrumentation.genai.openai',
            'official-legacy': 'opentelemetry.instrumentation.openai_v2'}.get(FAMILY)
    if inst:
        __import__(inst, fromlist=['x']).OpenAIInstrumentor().instrument(tracer_provider=tp)


def record(resp):
    """Keep what the provider returned for one model call."""
    d = resp.model_dump() if hasattr(resp, 'model_dump') else resp
    truth['calls'].append(d)


def get_weather(city: str) -> str:
    """Return the current weather for a city."""
    return f'Sunny, 21 C in {city} [TOOL-MARK-9K]'


WEATHER_TOOL = {'type': 'function', 'function': {
    'name': 'get_weather', 'description': 'Return the current weather for a city.',
    'parameters': {'type': 'object', 'properties': {'city': {'type': 'string'}}, 'required': ['city']}}}


def openai_workload():
    import openai
    client = openai.OpenAI()
    msgs = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': USER}]
    if WORKLOAD == 'chat':
        record(client.chat.completions.create(model=MODEL, messages=msgs, temperature=0.2, max_tokens=64))
    elif WORKLOAD == 'stream':
        chunks = list(client.chat.completions.create(model=MODEL, messages=msgs, temperature=0.2, max_tokens=64,
                                                     stream=True, stream_options={'include_usage': True}))
        truth['calls'].append({'stream_chunks': [c.model_dump() for c in chunks]})
    elif WORKLOAD == 'tools':
        first = client.chat.completions.create(model=MODEL, messages=msgs, tools=[WEATHER_TOOL])
        record(first)
        call = first.choices[0].message.tool_calls[0]
        result = get_weather(**json.loads(call.function.arguments))
        msgs += [first.choices[0].message.model_dump(exclude_none=True),
                 {'role': 'tool', 'tool_call_id': call.id, 'content': result}]
        record(client.chat.completions.create(model=MODEL, messages=msgs, tools=[WEATHER_TOOL]))
    elif WORKLOAD == 'error':
        try:
            client.chat.completions.create(model=MODEL, messages=[msgs[0], {'role': 'user', 'content': USER + ' [MOCK_BAD_REQUEST]'}])
        except openai.BadRequestError as e:
            truth['calls'].append({'error': type(e).__name__, 'status': e.status_code, 'body': e.body})


def agents_workload():
    from agents import Agent, Runner, RunConfig, function_tool
    weather = function_tool(get_weather)

    @function_tool
    def lookup_invoice(invoice_id: str) -> str:
        """Look up an invoice by its id."""
        return f'Invoice {invoice_id}: 42.00 EUR, paid [TOOL-MARK-9K]'

    @function_tool
    def flaky_lookup(city: str) -> str:
        """Look up the weather; this tool always fails."""
        raise RuntimeError('weather service unavailable [ERR-MARK-5T]')

    if WORKLOAD == 'agent_tool':
        start = Agent(name='weather_agent', instructions=SYSTEM, model=MODEL, tools=[weather])
    elif WORKLOAD == 'tool_error':
        start = Agent(name='weather_agent', instructions=SYSTEM, model=MODEL, tools=[flaky_lookup])
    else:
        billing = Agent(name='billing_agent', instructions='You answer billing questions. [SYS-MARK-7Q]',
                        model=MODEL, tools=[lookup_invoice])
        start = Agent(name='triage_agent', instructions=SYSTEM + ' Hand billing questions to billing_agent.',
                      model=MODEL, handoffs=[billing])
    prompt = 'Why was I charged twice on invoice INV-77? [USER-MARK-3F]' if WORKLOAD == 'handoff' else USER
    result = Runner.run_sync(start, prompt, run_config=RunConfig(workflow_name=f'bench_{WORKLOAD}'))
    for r in result.raw_responses:
        truth['calls'].append({'usage': r.usage.__dict__ if hasattr(r.usage, '__dict__') else str(r.usage),
                               'response_id': r.response_id, 'output': [o.model_dump() for o in r.output]})
    truth['final_output'] = str(result.final_output)
    truth['last_agent'] = result.last_agent.name


(agents_workload if WORKLOAD in AGENT_WORKLOADS else openai_workload)()
tp.force_flush(); lp.force_flush()
tp.shutdown(); lp.shutdown()
with open(TRUTH, 'w') as f:
    json.dump(truth, f, indent=1, default=str)
