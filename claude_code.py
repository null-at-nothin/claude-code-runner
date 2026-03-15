#!/usr/bin/env python3
import os
os.environ.setdefault("IS_SANDBOX", "1")  # bypassPermissions działa jako root tylko w sandbox mode

"""
Claude Code skill — multi-agent local SDK runner.

Usage:
  python3 claude_code.py run "build a FastAPI app" --agent dev --dir /workspace/myapp
  python3 claude_code.py run "write tests" --agent tester --dir /workspace/myapp --async
  python3 claude_code.py resume dev "add error handling"
  python3 claude_code.py status
  python3 claude_code.py status dev
  python3 claude_code.py logs dev
  python3 claude_code.py kill dev
  python3 claude_code.py list
"""

import asyncio
import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Optional
from enum import Enum

from claude_agent_sdk import query, ClaudeAgentOptions
from claude_agent_sdk.types import (
    AssistantMessage, ResultMessage, SystemMessage,
    UserMessage, TextBlock, ToolUseBlock, ToolResultBlock,
)

try:
    from claude_agent_sdk.types import ThinkingBlock
except ImportError:
    ThinkingBlock = None

STATE_DIR = Path("/workspace/skills/claude_code/agents")
STATE_DIR.mkdir(parents=True, exist_ok=True)


# ── State persistence ──────────────────────────────────────────────────────────

def state_file(agent: str) -> Path:
    return STATE_DIR / f"{agent}.json"


def load_state(agent: str) -> dict:
    f = state_file(agent)
    if f.exists():
        return json.loads(f.read_text())
    return {}


def save_state(agent: str, data: dict):
    state_file(agent).write_text(json.dumps(data, indent=2))


def log_file(agent: str) -> Path:
    return STATE_DIR / f"{agent}.log"


def append_log(agent: str, line: str):
    with open(log_file(agent), "a") as f:
        ts = time.strftime("%H:%M:%S")
        f.write(f"[{ts}] {line}\n")


# ── Core runner ────────────────────────────────────────────────────────────────

async def run_agent(
    agent: str,
    prompt: str,
    cwd: str = "/workspace",
    system: Optional[str] = None,
    resume_id: Optional[str] = None,
    max_turns: int = 50,
    stream_to_stdout: bool = True,
) -> dict:
    """Run a prompt for a named agent. Returns result dict."""

    options = ClaudeAgentOptions(
        max_turns=max_turns,
        cwd=cwd,
        system_prompt=system,
        resume=resume_id,
        permission_mode="bypassPermissions",
    )

    state = load_state(agent)
    state.update({
        "agent": agent,
        "status": "running",
        "started_at": time.time(),
        "prompt": prompt[:200],
        "cwd": cwd,
    })
    save_state(agent, state)
    append_log(agent, f"START prompt={prompt[:100]}")

    result_text = ""
    session_id = resume_id
    cost = 0.0
    turns = 0
    tool_count = 0

    try:
        async for msg in query(prompt=prompt, options=options):
            if isinstance(msg, SystemMessage):
                sid = msg.data.get("session_id")
                if sid:
                    session_id = sid
                    state["session_id"] = sid
                    save_state(agent, state)

            elif isinstance(msg, AssistantMessage):
                for block in msg.content:
                    if isinstance(block, TextBlock) and block.text:
                        result_text += block.text
                        if stream_to_stdout:
                            print(block.text, end="", flush=True)
                        append_log(agent, f"TEXT {block.text[:100]}")
                    elif isinstance(block, ToolUseBlock):
                        tool_count += 1
                        tool_info = f"🔧 [{agent}] {block.name}({str(block.input)[:80]})"
                        if stream_to_stdout:
                            print(f"\n{tool_info}", flush=True)
                        append_log(agent, f"TOOL {block.name} input={str(block.input)[:100]}")
                    elif ThinkingBlock and isinstance(block, ThinkingBlock):
                        append_log(agent, f"THINK {block.thinking[:80]}")

            elif isinstance(msg, ResultMessage):
                cost = msg.total_cost_usd or 0
                turns = msg.num_turns or 0
                if msg.result and not result_text:
                    result_text = msg.result
                append_log(agent, f"DONE turns={turns} cost=${cost:.4f}")

        state.update({
            "status": "done",
            "session_id": session_id,
            "last_result": result_text[:500],
            "cost_usd": round(cost, 4),
            "turns": turns,
            "tool_calls": tool_count,
            "completed_at": time.time(),
        })
        save_state(agent, state)

        return {
            "agent": agent,
            "result": result_text,
            "session_id": session_id,
            "cost_usd": cost,
            "turns": turns,
            "tool_calls": tool_count,
        }

    except Exception as e:
        state.update({"status": "error", "error": str(e), "completed_at": time.time()})
        save_state(agent, state)
        append_log(agent, f"ERROR {e}")
        raise


# ── Background task registry ───────────────────────────────────────────────────

_running: dict[str, asyncio.Task] = {}


async def run_background(agent: str, prompt: str, cwd: str, system: Optional[str], resume_id: Optional[str]):
    try:
        await run_agent(agent, prompt, cwd=cwd, system=system, resume_id=resume_id, stream_to_stdout=False)
    except Exception as e:
        pass  # already saved to state
    finally:
        _running.pop(agent, None)


# ── CLI commands ───────────────────────────────────────────────────────────────

def cmd_run(args):
    agent = args.agent or "default"
    resume_id = None

    if args.resume_last:
        state = load_state(agent)
        resume_id = state.get("session_id")
        if not resume_id:
            print(f"[{agent}] No session to resume.", file=sys.stderr)
            sys.exit(1)

    if args.background:
        # Write queued state immediately
        save_state(agent, {
            "agent": agent,
            "status": "queued",
            "prompt": args.task[:200],
            "cwd": args.dir,
            "queued_at": time.time(),
        })

        async def _run():
            await run_background(agent, args.task, args.dir, args.system, resume_id)

        asyncio.run(_run())
        # For background mode we just run it (asyncio.run blocks until done anyway in CLI)
        # True fire-and-forget would need a daemon process — for now async = run + show progress
        state = load_state(agent)
        print(f"\n✅ [{agent}] done | turns: {state.get('turns', '?')} | cost: ${state.get('cost_usd', 0):.4f}")
    else:
        print(f"▶ [{agent}] running...\n")
        result = asyncio.run(run_agent(
            agent, args.task,
            cwd=args.dir,
            system=args.system,
            resume_id=resume_id,
        ))
        print(f"\n\n✅ [{agent}] done | session: {result['session_id']} | turns: {result['turns']} | cost: ${result['cost_usd']:.4f} | tools: {result['tool_calls']}")


def cmd_resume(args):
    agent = args.agent or "default"
    state = load_state(agent)
    resume_id = args.session or state.get("session_id")
    if not resume_id:
        print(f"[{agent}] No session found.", file=sys.stderr)
        sys.exit(1)

    print(f"↩ [{agent}] resuming {resume_id[:8]}...\n")
    result = asyncio.run(run_agent(
        agent, args.task,
        cwd=state.get("cwd", "/workspace"),
        resume_id=resume_id,
    ))
    print(f"\n\n✅ [{agent}] done | turns: {result['turns']} | cost: ${result['cost_usd']:.4f}")


def cmd_status(args):
    agent = args.agent

    if agent:
        state = load_state(agent)
        if not state:
            print(f"[{agent}] No state found.")
            return
        print(f"Agent:    {agent}")
        print(f"Status:   {state.get('status', '?')}")
        print(f"Session:  {state.get('session_id', 'none')}")
        print(f"Cost:     ${state.get('cost_usd', 0):.4f}")
        print(f"Turns:    {state.get('turns', 0)}")
        print(f"Tools:    {state.get('tool_calls', 0)}")
        print(f"Last:     {state.get('last_result', '')[:200]}")
    else:
        # List all agents
        files = list(STATE_DIR.glob("*.json"))
        if not files:
            print("No agents found.")
            return
        print(f"{'AGENT':<16} {'STATUS':<10} {'SESSION':<12} {'COST':>8} {'TURNS':>6}")
        print("─" * 60)
        for f in sorted(files):
            s = json.loads(f.read_text())
            name = f.stem
            status = s.get("status", "?")
            sid = (s.get("session_id") or "none")[:10]
            cost = s.get("cost_usd", 0)
            turns = s.get("turns", 0)
            print(f"{name:<16} {status:<10} {sid:<12} ${cost:>7.4f} {turns:>6}")


def cmd_logs(args):
    agent = args.agent
    lf = log_file(agent)
    if not lf.exists():
        print(f"[{agent}] No logs found.")
        return
    lines = lf.read_text().splitlines()
    tail = args.tail or 50
    for line in lines[-tail:]:
        print(line)


def cmd_kill(args):
    agent = args.agent
    state = load_state(agent)
    if not state:
        print(f"[{agent}] No state found.")
        return
    state["status"] = "killed"
    save_state(agent, state)
    print(f"[{agent}] Marked as killed. (Note: can't interrupt running asyncio task from CLI — restart if stuck)")


def cmd_list(args):
    cmd_status(argparse.Namespace(agent=None))


def cmd_clear(args):
    agent = args.agent
    sf = state_file(agent)
    lf = log_file(agent)
    if sf.exists():
        sf.unlink()
    if lf.exists():
        lf.unlink()
    print(f"[{agent}] Cleared.")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Claude Code — multi-agent local SDK runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command")

    # run
    p = sub.add_parser("run", help="Run a prompt (new or resumed session)")
    p.add_argument("task", help="Prompt to run")
    p.add_argument("--agent", "-a", default="default", help="Agent name (default: 'default')")
    p.add_argument("--dir", "-d", default="/workspace", help="Working directory")
    p.add_argument("--system", "-s", default=None, help="System prompt override")
    p.add_argument("--async", dest="background", action="store_true", help="Run in background (fire and forget)")
    p.add_argument("--resume", dest="resume_last", action="store_true", help="Resume last session for this agent")

    # resume
    r = sub.add_parser("resume", help="Resume an agent's last session")
    r.add_argument("agent", help="Agent name")
    r.add_argument("task", help="Follow-up prompt")
    r.add_argument("--session", default=None, help="Specific session ID to resume")

    # status
    s = sub.add_parser("status", help="Show agent status")
    s.add_argument("agent", nargs="?", default=None, help="Agent name (omit for all)")

    # logs
    l = sub.add_parser("logs", help="Show agent logs")
    l.add_argument("agent", help="Agent name")
    l.add_argument("--tail", "-n", type=int, default=50, help="Last N lines")

    # kill
    k = sub.add_parser("kill", help="Mark agent as killed")
    k.add_argument("agent", help="Agent name")

    # list
    sub.add_parser("list", help="List all agents")

    # clear
    c = sub.add_parser("clear", help="Clear agent state and logs")
    c.add_argument("agent", help="Agent name")

    args = parser.parse_args()

    dispatch = {
        "run": cmd_run,
        "resume": cmd_resume,
        "status": cmd_status,
        "logs": cmd_logs,
        "kill": cmd_kill,
        "list": cmd_list,
        "clear": cmd_clear,
    }

    if args.command in dispatch:
        dispatch[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
