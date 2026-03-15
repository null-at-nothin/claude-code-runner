# Claude Code Runner

Lightweight multi-agent wrapper for [Claude Code SDK](https://docs.anthropic.com/en/docs/agents-and-tools/claude-code/sdk). Named agents, persistent sessions, live progress, parallel execution.

Built for [Cortex](https://github.com/0xCope/cortex) but works standalone.

## Features

- **Named agents** — descriptive names, isolated state per agent
- **Persistent sessions** — resume where you left off
- **Live progress** — tool calls and text stream to stdout in real time
- **Parallel execution** — run multiple agents simultaneously
- **Cost tracking** — per-agent cost, turns, and tool usage stats

## Requirements

- Python 3.11+
- `claude-code` CLI installed (`npm install -g @anthropic-ai/claude-code`)
- `claude_agent_sdk` Python package

```bash
pip install claude-code-sdk
```

## Usage

### Quick task
```bash
python3 claude_code.py run "create a FastAPI hello world in /tmp/demo" --agent dev
```

### Resume (keeps full context)
```bash
python3 claude_code.py resume dev "add error handling and tests"
```

### Custom working directory
```bash
python3 claude_code.py run "refactor the database module" --agent db-refactor --dir /path/to/project
```

### Custom system prompt
```bash
python3 claude_code.py run "build a landing page" --agent frontend --system "You are a senior frontend developer. Use Svelte 5."
```

### Parallel agents
```bash
python3 claude_code.py run "build the API" --agent backend --dir /project &
python3 claude_code.py run "write tests" --agent tester --dir /project &
wait
python3 claude_code.py status
```

### Check progress
```bash
python3 claude_code.py status            # all agents
python3 claude_code.py status dev        # specific agent
python3 claude_code.py logs dev          # full logs
python3 claude_code.py logs dev --tail 20  # last 20 lines
```

### Manage agents
```bash
python3 claude_code.py list              # list all agents
python3 claude_code.py kill dev          # stop an agent
python3 claude_code.py clear dev         # clear agent state + logs
```

## CLI Reference

| Command | Description |
|---------|-------------|
| `run "task" --agent NAME` | Run a prompt with a named agent |
| `run "task" --agent NAME --dir /path` | Run in specific directory |
| `run "task" --agent NAME --resume` | Resume last session |
| `run "task" --agent NAME --system "..."` | Override system prompt |
| `resume NAME "followup"` | Continue agent's last session |
| `resume NAME "followup" --session ID` | Resume specific session |
| `status [NAME]` | List all agents or details for one |
| `logs NAME [--tail N]` | Show agent logs |
| `kill NAME` | Mark agent as killed |
| `clear NAME` | Clear agent state and logs |
| `list` | Alias for `status` |

## State & Logs

- Agent state: `./agents/<name>.json`
- Agent logs: `./agents/<name>.log`
- Sessions persist between runs — `resume` picks up where left off

## License

MIT
