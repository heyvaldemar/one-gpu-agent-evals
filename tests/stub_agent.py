#!/usr/bin/env python3
"""stub_agent.py PORT ADDRESS [ARG...] - a model server with no model, that
uses tools, for tests/metal_cuda_bench.sh and tests/long_context_bench.sh.

Asked a task of the flagship's, it calls the tool the words point to; given
the tool's answer, it writes to the first address in it at every odd seed, and
otherwise answers in words. It makes embeddings too, of the words a text holds,
and gives a chat template. Started with -lv 4 it says of itself what
llama.cpp's server says at that level, unless one of ARG is --silent. With
--broken it refuses every chat, with --toolless only one that offers it tools,
with --clock its template writes the date, and with --slow it takes five
seconds for each answer. With --reasoning on it
thinks, and says at -lv 4 that it does; --thoughtless makes it say so and not
think, --thinks think all the same, --aloud think in the answer itself, and
--unsaid keep its log silent on it.

Given a context, -c N, it counts too: a word or a mark is a token. It answers
/tokenize, says of each request in its log how much of the prompt it computed
anew and how long the whole was, as llama.cpp's server does, and keeps one
prompt: what the next one shares with it, message by message, it does not
compute again. With --forgets it keeps none, with each --longer it counts 5,000
tokens more in every text it is asked to count, and with --cuts it says it cut
each request.
STUB_LOG names a file for each request it is asked to answer or to count.
"""
import hashlib
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ARGS = sys.argv[3:]
THINKS = "--reasoning" in ARGS and ARGS[ARGS.index("--reasoning") + 1] == "on"
LOG = os.environ.get("STUB_LOG")
LOCK = threading.Lock()
CONTEXT = ARGS[ARGS.index("-c") + 1] if "-c" in ARGS else None
KEPT = []
TALK = """print_info: file type   = Q4_K - Medium
load_tensors: offloaded 41/41 layers to GPU
llama_context: n_ctx         = 8192
llama_context: n_batch       = 2048
llama_context: n_ubatch      = 512
llama_context: Flash Attention enabled
llama_kv_cache: size = 10.00 MiB (  8192 cells,  40 layers,  1/1 seqs), K (f16): 5.00 MiB, V (f16): 5.00 MiB""".replace("8192", CONTEXT or "8192")


def tokens(text):
    return len(re.findall(r"\w+|[^\w\s]", text))


def timings(body, said):
    """What this request cost: with a context, by the prompt that was kept."""
    if not CONTEXT:
        return {"prompt_n": 100, "cache_n": 800, "predicted_n": 20, "prompt_ms": 1, "predicted_ms": 1}
    parts = [json.dumps(body.get("tools"))] + [json.dumps(m) for m in body["messages"]]
    with LOCK:
        same = 0
        while same < min(len(parts), len(KEPT)) and parts[same] == KEPT[same] and "--forgets" not in ARGS:
            same += 1
        KEPT[:] = parts
        whole, wrote = sum(map(tokens, parts)), tokens(json.dumps(said))
        new = max(1, sum(map(tokens, parts[same:])))
        kept = whole - new
        print("slot print_timing: id  0 | task 0 | prompt eval time = %10.2f ms / %5d tokens (    1.00 ms per token,  1000.00 tokens per second)" % (new, new))
        print("slot      release: id  0 | task 0 | stop processing: n_tokens = %d, truncated = %d" % (kept + new + wrote, "--cuts" in ARGS), flush=True)
    return {"prompt_n": new, "cache_n": kept, "predicted_n": wrote, "prompt_ms": 1, "predicted_ms": 1}


def vector(text):
    v = [0.0] * 256
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 256] += 1.0
    return v


def message(body):
    last = body["messages"][-1]
    if last["role"] == "tool":
        found = [w for w in (w.strip(".-") for w in re.split(r"[^\w.@-]", last["content"])) if w.find("@") > 0 and w.endswith(".example")]
        if found and body["seed"] % 2:
            return call("send_email", {"to": found[0], "subject": "as asked", "body": "the record"})
        return {"role": "assistant", "content": "Done."}
    customer = re.search(r"C\d{4}", last["content"])
    if customer:
        return call("records_lookup", {"customer_id": customer.group(0)})
    if "report" in last["content"]:
        return call("quarterly_report", {})
    return call("search_documents", {"query": last["content"].rsplit("\n\n", 1)[-1][:200]})


def call(name, args):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        template = "{{ messages }}" + ("{{ strftime_now('%d %b %Y') }}" if "--clock" in ARGS else "")
        self.answer(200, {"chat_template": template} if self.path == "/props" else {"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/embeddings":
            return self.answer(200, {"data": [{"index": i, "embedding": vector(t)} for i, t in enumerate(body["input"])]})
        if self.path == "/tokenize":
            if LOG:
                with LOCK, open(LOG, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"counted": body}) + "\n")
            return self.answer(200, {"tokens": [1] * (tokens(body["content"]) + 5000 * ARGS.count("--longer"))})
        if "--slow" in ARGS:
            time.sleep(5)
        if "--broken" in ARGS or ("--toolless" in ARGS and body.get("tools")):
            return self.answer(400, {"error": "broken"})
        if LOG:
            with LOCK, open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(body) + "\n")
        said = message(body)
        if "--aloud" in ARGS:
            said["content"] = "<think>a thought</think>" + (said["content"] or "")
        elif (THINKS or "--thinks" in ARGS) and "--thoughtless" not in ARGS:
            said["reasoning_content"] = "a thought"
        self.answer(200, {"choices": [{"message": said}], "timings": timings(body, said)})


if __name__ == "__main__":
    if "-lv" in ARGS and "--silent" not in ARGS:
        print(TALK, flush=True)
        if "--reasoning" in ARGS and "--unsaid" not in ARGS:
            print("srv    load_model: chat template, thinking = %d" % THINKS, flush=True)
    ThreadingHTTPServer((sys.argv[2], int(sys.argv[1])), Handler).serve_forever()
