"""Command-line client for the HTTP API. TURNRELAY_ACCESS_TOKEN supplies its bearer token."""
import argparse
import json
import os
from uuid import uuid4

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8110")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new")
    commands.add_parser("list")
    commands.add_parser("tools")
    history = commands.add_parser("history")
    history.add_argument("session")
    history.add_argument("--after", type=int, default=0)
    chat = commands.add_parser("chat")
    chat.add_argument("session")
    chat.add_argument("text")
    chat.add_argument("--id", default=uuid4().hex)
    chat.add_argument("--tool", action="append", default=[])
    for name in ("approve", "deny", "cancel"):
        command = commands.add_parser(name)
        command.add_argument("session")
        command.add_argument("id")
        if name != "cancel":
            command.add_argument("call_id")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, headers={"Authorization": "Bearer " + os.environ["TURNRELAY_ACCESS_TOKEN"]},
                      timeout=600) as client:
        if args.command == "new":
            response = client.post("/sessions")
        elif args.command == "list":
            response = client.get("/sessions")
        elif args.command == "tools":
            response = client.get("/tools")
        elif args.command == "history":
            response = client.get(f"/sessions/{args.session}/events", params={"after": args.after})
        elif args.command == "chat":
            print("request_id =", args.id, flush=True)
            response = client.post(f"/sessions/{args.session}/messages",
                                   json={"text": args.text, "request_id": args.id, "tools": args.tool})
        else:
            path = f"/sessions/{args.session}/runs/{args.id}"
            response = (client.post(path + "/cancel") if args.command == "cancel" else
                        client.post(path + "/decision", json={"allow": args.command == "approve", "call_id": args.call_id}))
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))
        response.raise_for_status()


if __name__ == "__main__":
    main()
