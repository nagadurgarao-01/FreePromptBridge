# FreePromptBridge

FreePromptBridge is a free local HTTP API for browser-based chat platforms. A Chromium worker sends prompts to the configured site and returns its answers to your scripts. The local bridge does not need a provider API key. Access and automation permissions depend on the site.

The worker includes a ChatGPT configuration. [OpenAI's consumer terms](https://openai.com/policies/terms-of-use/) prohibit automated extraction of output. Use a platform and account where you have permission to automate the browser. The project license covers the local bridge code.

The receiver stores conversations and task status in SQLite. The browser worker processes questions in a dedicated Chromium profile and returns completed answers to the receiver.

## Setup

Install the dependencies from the project root on a machine with a graphical desktop.

```shell
uv sync --locked
uv run playwright install chromium
```

Start the receiver and worker in separate terminals. The worker command below selects the built-in ChatGPT configuration. For a different site, pass a platform file as described below.

```shell
uv run uvicorn Unbantu.receiver:app --host 127.0.0.1 --port 8000
uv run python -m Unbantu.automation
```

Start the interactive client in a third terminal with `uv run python ask_brain.py`. The client polls until the worker returns an answer or reports a failure.

## Use another platform

Create a JSON file for a page that opens a new chat. Use CSS selectors that match the page's composer, send button and assistant messages. The completion selector must match the assistant message itself once it has finished generating. This example uses placeholder selectors.

```json
{
  "url": "https://chat.example.com/new",
  "composer": "textarea[name='prompt']",
  "send": "button[type='submit']",
  "response": "[data-role='assistant']",
  "completed_response": "[data-role='assistant'][data-state='complete']"
}
```

If the site requires sign-in, run the first command once. Start the receiver as usual, then run the second command to process questions with that platform.

```shell
uv run python -m Unbantu.automation --platform platform.json --login
uv run python -m Unbantu.automation --platform platform.json
```

Use the final chat URL after sign-in. A configured worker refuses to send prompts across origins, and each configured origin gets a separate browser profile by default. Keep one platform per receiver queue. If you want multiple platforms available at once, run separate receivers with different ports and SQLite databases.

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
