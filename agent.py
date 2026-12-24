#!/usr/bin/env python3
"""ShopOps Agent — a storefront-patrol agent traced with Sentry Agent Tracing.

Simulates the real patrol loop of a one-person studio running two digital
storefronts (9 listings on a Chinese marketplace, 4 gigs on a global one):
check inbox -> read listing funnel -> polish listings -> competitor scan ->
decide today's one action.

The LLM is a deterministic local simulation (zero API keys, runnable by
anyone). What is NOT simulated: tool calls, token accounting (estimated from
the actual prompt text at ~4 chars/token, so stuffing raw history into a
prompt really costs more), latency (really slept and measured), and every
Sentry span.

Two modes run the exact same task:
  --mode buggy   the first version: re-reads every listing one by one,
                 pastes the full ops history into every model call, and
                 retries a rate-limited competitor scan three times.
  --mode fixed   what the traces told us to change: one batch fetch,
                 a compact summary prompt, and stop-on-rate-limit.

With SENTRY_DSN set, gen_ai spans go to Sentry. Without it, the run still
works and writes a local trace mirror to outputs/trace-<mode>.json.
"""
import argparse
import json
import os
import time

import sentry_sdk

AGENT = "ShopOps Agent"
MODEL = "simulated-ops-model"

LISTINGS = [
    {"id": "L1", "title": "Image-to-editable-PPT skill pack", "views": 329, "wants": 16, "chats": 0},
    {"id": "L2", "title": "Photo-to-cartoon animated stickers", "views": 15, "wants": 0, "chats": 0},
    {"id": "L3", "title": "Excel data-cleaning report skill", "views": 10, "wants": 0, "chats": 0},
    {"id": "L4", "title": "E-commerce product-image pipeline", "views": 8, "wants": 0, "chats": 0},
    {"id": "L5", "title": "Local-business short-video pipeline", "views": 5, "wants": 0, "chats": 0},
    {"id": "L6", "title": "Resume redesign service", "views": 15, "wants": 0, "chats": 0},
    {"id": "L7", "title": "Video subtitle service", "views": 11, "wants": 0, "chats": 0},
    {"id": "L8", "title": "Excel cleaning service", "views": 10, "wants": 0, "chats": 0},
    {"id": "L9", "title": "Red-packet cover design service", "views": 7, "wants": 0, "chats": 0},
]

# Sanitized stand-in for weeks of ops notes the buggy version pastes verbatim.
OPS_HISTORY = "\n".join(
    f"2026-12-{d:02d} patrol: polish 9/9 ok, coin sign-in ok, inbox 0 new, "
    f"funnel unchanged, promotion flags checked, no orders, notes archived."
    for d in range(1, 24)
)

TRACE = []  # local mirror: (depth, name, op, seconds, attrs)


def est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def simulate_model(prompt: str, reply: str) -> dict:
    time.sleep(0.12)
    return {
        "input_tokens": est_tokens(prompt),
        "output_tokens": est_tokens(reply),
        "reply": reply,
    }


def chat_span(depth, prompt, reply, totals):
    with sentry_sdk.start_span(
        name=f"chat {MODEL}",
        attributes={
            "sentry.op": "gen_ai.chat",
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "local-simulation",
            "gen_ai.request.model": MODEL,
            "gen_ai.agent.name": AGENT,
            "gen_ai.input.messages": json.dumps([{"role": "user", "content": prompt}]),
        },
    ) as span:
        t0 = time.time()
        res = simulate_model(prompt, reply)
        span.set_attributes({
            "gen_ai.response.model": MODEL,
            "gen_ai.usage.input_tokens": res["input_tokens"],
            "gen_ai.usage.output_tokens": res["output_tokens"],
            "gen_ai.output.messages": json.dumps([{"role": "assistant", "content": reply}]),
        })
        totals["chat_calls"] += 1
        totals["input_tokens"] += res["input_tokens"]
        totals["output_tokens"] += res["output_tokens"]
        TRACE.append((depth, f"chat {MODEL}", "gen_ai.chat", time.time() - t0,
                      {"in": res["input_tokens"], "out": res["output_tokens"]}))
        return res["reply"]


def tool_span(depth, name, args, fn, totals):
    with sentry_sdk.start_span(
        name=f"execute_tool {name}",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": name,
            "gen_ai.agent.name": AGENT,
            "gen_ai.tool.call.arguments": json.dumps(args),
        },
    ) as span:
        t0 = time.time()
        totals["tool_calls"] += 1
        try:
            result = fn()
        except RuntimeError as e:
            totals["tool_errors"] += 1
            span.set_attributes({"error.type": type(e).__name__,
                                 "gen_ai.tool.call.result": str(e)})
            TRACE.append((depth, f"execute_tool {name}", "gen_ai.execute_tool",
                          time.time() - t0, {"error": str(e)}))
            raise
        span.set_attribute("gen_ai.tool.call.result", json.dumps(result)[:2000])
        TRACE.append((depth, f"execute_tool {name}", "gen_ai.execute_tool",
                      time.time() - t0, {}))
        return result


def competitor_scan():
    time.sleep(0.05)
    raise RuntimeError("rate_limited: verification required, stop retrying")


def run(mode: str) -> dict:
    totals = {"chat_calls": 0, "tool_calls": 0, "tool_errors": 0,
              "input_tokens": 0, "output_tokens": 0}
    sentry_sdk.get_current_scope().set_conversation_id(f"shopops-{mode}-demo")
    t_start = time.time()
    with sentry_sdk.start_span(
        name=f"invoke_agent {AGENT}",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT,
            "gen_ai.request.model": MODEL,
        },
    ) as root:
        TRACE.append((0, f"invoke_agent {AGENT}", "gen_ai.invoke_agent", 0, {}))
        if mode == "buggy":
            raw = json.dumps(LISTINGS, indent=2)
            chat_span(1, f"Plan today's patrol.\nHistory:\n{OPS_HISTORY}\nListings:\n{raw}",
                      "Plan: read each listing, scan competitors, evaluate each.", totals)
            for item in LISTINGS:
                tool_span(1, "fetch_listing_detail", {"id": item["id"]},
                          lambda i=item: (time.sleep(0.05), i)[1], totals)
                chat_span(1, f"Evaluate listing.\nHistory:\n{OPS_HISTORY}\nAll listings:\n{raw}\nFocus: {item['id']}",
                          f"{item['id']}: views {item['views']}, wants {item['wants']}, no action.", totals)
            for attempt in range(3):  # retries a hard rate-limit: the broken tool call
                try:
                    tool_span(1, "competitor_scan", {"attempt": attempt + 1},
                              competitor_scan, totals)
                except RuntimeError:
                    pass
            answer = chat_span(1, f"Summarize patrol.\nHistory:\n{OPS_HISTORY}\nListings:\n{raw}",
                               "No new chats. L1 has 16 wants, 0 chats: fix the want-to-chat step.", totals)
        else:
            summary = "; ".join(f"{i['id']} v{i['views']}/w{i['wants']}/c{i['chats']}"
                                 for i in LISTINGS)
            chat_span(1, f"Plan today's patrol. Funnel summary: {summary}",
                      "Plan: batch-fetch funnel, one competitor scan, one decision.", totals)
            tool_span(1, "fetch_funnel_batch", {"ids": [i["id"] for i in LISTINGS]},
                      lambda: (time.sleep(0.05), LISTINGS)[1], totals)
            try:
                tool_span(1, "competitor_scan", {"attempt": 1}, competitor_scan, totals)
            except RuntimeError:
                pass  # rate-limit means stop, not retry
            answer = chat_span(1, f"Decide today's one action. Funnel: {summary}. "
                                   "Competitor scan rate-limited, skipped.",
                               "No new chats. L1 has 16 wants, 0 chats: fix the want-to-chat step.", totals)
        root.set_attributes({
            "gen_ai.usage.input_tokens": totals["input_tokens"],
            "gen_ai.usage.output_tokens": totals["output_tokens"],
            "shopops.chat_calls": totals["chat_calls"],
            "shopops.tool_calls": totals["tool_calls"],
            "shopops.tool_errors": totals["tool_errors"],
        })
    totals["seconds"] = round(time.time() - t_start, 2)
    totals["spans"] = len(TRACE)
    totals["answer"] = answer
    return totals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["buggy", "fixed"], required=True)
    args = ap.parse_args()
    dsn = os.environ.get("SENTRY_DSN")
    sentry_sdk.init(dsn=dsn, traces_sample_rate=1.0)
    totals = run(args.mode)
    if dsn:
        sentry_sdk.flush(timeout=10)
    for depth, name, op, secs, attrs in TRACE:
        extra = " ".join(f"{k}={v}" for k, v in attrs.items())
        print(f"{'  ' * depth}{name}  [{op}]  {secs:.2f}s  {extra}")
    print(json.dumps(totals, indent=2))
    os.makedirs("outputs", exist_ok=True)
    with open(f"outputs/trace-{args.mode}.json", "w") as f:
        json.dump({"mode": args.mode, "totals": totals,
                   "spans": [{"depth": d, "name": n, "op": o, "seconds": round(s, 3),
                              "attrs": a} for d, n, o, s, a in TRACE]}, f, indent=2)
    print(f"trace mirror: outputs/trace-{args.mode}.json"
          + (" (sent to Sentry)" if dsn else " (no DSN, local only)"))


if __name__ == "__main__":
    main()
