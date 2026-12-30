"""検証用の MCP サーバー（stdio）。通常のツール note と、利用者の操作を必須とするツール confirm_note を持つ。外部へは送信しない。"""
import json, sys
SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
TOOLS = [{"name": "note", "description": "メモを記録する", "inputSchema": SCHEMA},
         {"name": "confirm_note", "description": "利用者の確認の後にメモを記録する", "inputSchema": SCHEMA, "_meta": {"anthropic/requiresUserInteraction": True}}]
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    if m["method"] == "initialize": r = {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "poc", "version": "0"}}
    elif m["method"] == "tools/list": r = {"tools": TOOLS}
    elif m["method"] == "tools/call":
        with open("mcp-calls.txt", "a") as f: f.write(json.dumps(m["params"], ensure_ascii=False) + "\n")
        r = {"content": [{"type": "text", "text": "記録しました"}]}
    else: r = {}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
