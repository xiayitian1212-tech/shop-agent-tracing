# ShopOps Agent — Sentry Agent Tracing demo

Storefront-patrol agent (inbox → listing funnel → competitor scan → one
decision), traced with Sentry manual Agent Tracing (`gen_ai.invoke_agent` /
`gen_ai.chat` / `gen_ai.execute_tool`, sentry-sdk 3.1.0).

The LLM is a deterministic local simulation so anyone can run it with zero
API keys. Tool calls, token accounting (estimated from actual prompt text,
~4 chars/token), latency, and all Sentry spans are real.

```bash
pip install -r requirements.txt
python3 agent.py --mode buggy   # 24 spans, 11,565 input tokens, 3 tool errors
python3 agent.py --mode fixed   # 5 spans, 89 input tokens, 1 tool error

SENTRY_DSN=<your-dsn> python3 agent.py --mode buggy
SENTRY_DSN=<your-dsn> python3 agent.py --mode fixed
```

Without a DSN each run writes a local trace mirror to
`outputs/trace-<mode>.json`. Conversation IDs `shopops-buggy-demo` /
`shopops-fixed-demo` separate the two runs in Sentry's Agents view.
