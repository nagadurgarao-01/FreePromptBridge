# FreePromptBridge

FreePromptBridge is a free local HTTP API for browser-based chat platforms. A Chromium worker sends prompts to the configured site and returns its answers to your scripts. The local bridge does not need a provider API key. Access and automation permissions depend on the site.

The worker includes a ChatGPT configuration. [OpenAI's consumer terms](https://openai.com/policies/terms-of-use/) prohibit automated extraction of output. Use a platform and account where you have permission to automate the browser. The project license covers the local bridge code.

The receiver stores conversations and task status in SQLite. The browser worker processes questions in a dedicated Chromium profile and returns completed answers to the receiver.

## Quick start

### 1. Install

On a machine with a graphical desktop, install [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/). The project requires Python 3.12 or newer. Run these commands in a terminal.

```sh
git clone https://github.com/nagadurgarao-01/FreePromptBridge.git
cd FreePromptBridge
uv sync --locked
uv run playwright install chromium
```

### 2. Configure your chat platform

Create `platform.json` in the project folder. The URL and CSS selectors below are placeholders. Open your platform in a browser, use Developer Tools → Inspect to find its controls, and replace each value.

```json
{
  "url": "https://chat.example.com/new",
  "composer": "textarea[name='prompt']",
  "send": "button[type='submit']",
  "response": "[data-role='assistant']",
  "completed_response": "[data-role='assistant'][data-state='complete']"
}
```

- `url` should open a fresh chat. Use the final URL after sign-in.
- `composer` and `send` should each select one element. The composer must accept text.
- `response` should match assistant messages. `completed_response` must match that same message element once generation has finished.

If sign-in is required, run the command below once. Sign in in the Chromium window and press Enter in the terminal to save the profile.

```sh
uv run python -m Unbantu.automation --platform platform.json --login
```

### 3. Start the receiver and worker

Run each command in its own terminal from the project folder. The receiver listens on your machine only.

```sh
uv run uvicorn Unbantu.receiver:app --host 127.0.0.1 --port 8000
```

```sh
uv run python -m Unbantu.automation --platform platform.json
```

Wait for the worker to print `Waiting for questions...`.

### 4. Make your first API call

Save the following as `first_call.py` and run `uv run python first_call.py` in a third terminal. The example submits a question to `POST /ask` and polls `GET /task/{task_id}` for the answer.

```python
import time

import requests

base_url = "http://127.0.0.1:8000"

with requests.Session() as client:
    response = client.post(
        f"{base_url}/ask",
        json={"prompt": "Explain gravity in one sentence."},
        timeout=10,
    )
    response.raise_for_status()
    task = response.json()
    task_url = f"{base_url}/task/{task['task_id']}"

    deadline = time.monotonic() + 300
    while (remaining := deadline - time.monotonic()) > 0:
        response = client.get(task_url, timeout=min(10, remaining))
        response.raise_for_status()
        result = response.json()

        if result["status"] == "completed":
            print(result["answer"])
            print("Session ID:", task["session_id"])
            break
        if result["status"] == "failed":
            raise RuntimeError(result.get("error") or "The browser worker failed.")

        time.sleep(max(0, min(2, deadline - time.monotonic())))
    else:
        raise TimeoutError(f"No answer within 5 minutes. Task ID {task['task_id']}")
```

To continue the conversation, include `"session_id": task["session_id"]` with your next `POST /ask` request. If you'd rather chat from the terminal, run `uv run python ask_brain.py`.

## Platform and profile settings

A configured worker refuses to send prompts across origins, and each configured origin gets a separate browser profile by default. Keep one platform per receiver queue. To use multiple platforms at once, run separate receivers with different ports and SQLite databases.


## Task recovery

The receiver keeps queued tasks, task status, and conversation history in the same SQLite database. A browser worker renews its 30-second claim every 10 seconds while working. If the worker crashes, another worker can reclaim the same task once the claim expires. The receiver rejects results from expired or replaced claims and saves at most one assistant message per task. Recovery can submit the prompt to ChatGPT again if the first worker stopped before saving the answer.

Restart the receiver and worker together when upgrading to claim-based recovery.

| Variable | Default |
| --- | --- |
| `PYAUTO_API_URL` | `http://127.0.0.1:8000` for the client and worker |
| `PYAUTO_BROWSER_PROFILE` | `~/.pyauto/browser` for the built-in configuration, or an origin-specific profile under `~/.pyauto/profiles` |
| `PYAUTO_DB_PATH` | `Unbantu/conversation_memory.db`, or the existing project-root `conversation_memory.db` if present |

Use an absolute path to choose a different database. Run one worker per profile and keep the profile private since it stores sign-in state.

## License

[MIT](LICENSE) © 2026 Kothem Naga Durga Rao.
