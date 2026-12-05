#!/usr/bin/env python3
"""A stand-in for agy in tests: `models`, `usage`, and a print-mode run that emits stream-json events.

The request (the text after "[Request]") steers it: `SLEEP n` sleeps before answering, `FAIL` exits 1,
`READ path` reports a read_file step on path. The answer is "echo: <request>" plus the conversation it ran in.
"""
import json
import sys
import time
import uuid

args = sys.argv[1:]
if args[:1] == ["models"]:
    print("Fetching available models...", file=sys.stderr)
    print("gemini-4-neon-high\tGemini 4 Neon (High)\ngemini-4-carbon-low\tGemini 4 Carbon (Low)")
    sys.exit(0)
if args[:1] == ["usage"]:
    print(json.dumps({"response": "Gemini Models\tWeekly Limit Remaining\t97%\t2026-12-12T09:24:17Z\n"
                                  "Gemini Models\tFive Hour Limit Remaining\t93%\t2026-12-05T14:24:17Z\n"
                                  "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n"}))
    sys.exit(0)

prompt = next(a.split("=", 1)[1] for a in args if a.startswith("--print="))
conv = args[args.index("--conversation") + 1] if "--conversation" in args else str(uuid.uuid4())
model = args[args.index("--model") + 1]
request = prompt.split("[Request]\n", 1)[-1]


def emit(event):
    print(json.dumps(event), flush=True)


emit({"event": "init", "conversation_id": conv, "init": {"model": model}})
emit({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": 0, "state": "DONE",
                                              "step_type": "user_input"}})
i = 1
for line in request.splitlines():
    if line.startswith("READ "):
        emit({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": i, "state": "DONE",
                                                      "step_type": "tool", "tool_name": "read_file",
                                                      "tool_info": {"name": "read_file",
                                                                    "parameters": {"Path": line[5:].strip()}}}})
        i += 1
    if line.startswith("SLEEP "):
        emit({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": i, "state": "ACTIVE",
                                                      "step_type": "tool", "tool_name": "run_command",
                                                      "tool_info": {"name": "run_command",
                                                                    "parameters": {"CommandLine": "sleep"}}}})
        time.sleep(float(line.split()[1]))
if "FAIL" in request:
    print("boom", file=sys.stderr)
    sys.exit(1)
full = "yes" if "--dangerously-skip-permissions" in args else "no"
answer = f"echo: {request.strip()}\nconversation: {conv}\nmodel: {model}\nfull access: {full}"
for part in (answer[:10], answer[10:]):
    emit({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": i, "state": "ACTIVE",
                                                  "step_type": "agent_response", "text_delta": part}})
emit({"event": "step_update", "step_update": {"conversation_id": conv, "step_index": i, "state": "DONE",
                                              "step_type": "agent_response", "duration_seconds": 0.1}})
emit({"event": "result", "result": {"conversation_id": conv, "status": "SUCCESS", "response": answer,
                                    "usage": {"input_tokens": 10, "output_tokens": 5, "thinking_tokens": 1}}})
