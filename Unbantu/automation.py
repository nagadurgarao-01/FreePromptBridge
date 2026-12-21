import argparse
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from urllib.parse import quote, urlsplit

import requests
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright

API_URL = os.environ.get("PYAUTO_API_URL", "http://127.0.0.1:8000").rstrip("/")
CHATGPT_URL = "https://chatgpt.com/"
PROFILE_DIR = Path(
    os.environ.get("PYAUTO_BROWSER_PROFILE", Path.home() / ".pyauto" / "browser")
).expanduser().resolve()
UI_TIMEOUT_MS = 30_000
ANSWER_TIMEOUT_MS = 180_000

GUEST_ASSISTANT = '[data-message-role="assistant"]'
ASSISTANT_MESSAGE = f'[data-message-author-role="assistant"], {GUEST_ASSISTANT}'
TURN = '[data-testid^="conversation-turn-"]'
COPY_ACTION = '[data-testid="copy-turn-action-button"], button[aria-label="Copy"]'
STOP_ACTION = '[data-testid="stop-button"], button[aria-label="Stop generating"]'


@dataclass(frozen=True)
class Platform:
    url: str
    composer: str
    send: str
    response: str
    completed_response: str

    @classmethod
    def load(cls, path):
        values = json.loads(path.read_text(encoding="utf-8"))
        fields = ("url", "composer", "send", "response", "completed_response")
        if not isinstance(values, dict) or set(values) != set(fields) or any(
            not isinstance(values[field], str) or not values[field].strip() for field in fields
        ):
            raise ValueError("A platform file requires nonempty url, composer, send, response and completed_response fields.")
        platform = cls(**{field: values[field].strip() for field in fields})
        platform.origin(platform.url)
        return platform

    @staticmethod
    def origin(url):
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
            raise ValueError("The platform URL must be an HTTP or HTTPS address without credentials.")
        return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)

    def check_page(self, page):
        if self.origin(page.url) != self.origin(self.url):
            raise RuntimeError("The page redirected to another site. Sign in first or use the final chat URL.")

    def profile_dir(self):
        scheme, host, port = self.origin(self.url)
        fallback = Path.home() / ".pyauto" / "profiles" / quote(f"{scheme}-{host}-{port}", safe="")
        return Path(os.environ.get("PYAUTO_BROWSER_PROFILE", fallback)).expanduser().resolve()


def open_new_chat(page, platform=None):
    page.goto(platform.url if platform else CHATGPT_URL, wait_until="domcontentloaded", timeout=UI_TIMEOUT_MS)
    if platform:
        platform.check_page(page)
        composer = page.locator(platform.composer)
    else:
        composer = page.locator("#prompt-textarea").or_(
            page.get_by_role("textbox", name=re.compile(r"^(Message ChatGPT|Ask anything|Chat with ChatGPT|Ask ChatGPT)$", re.I))
        ).first
    composer.wait_for(state="visible", timeout=UI_TIMEOUT_MS)
    return composer


def submit_configured_question(page, composer, prompt, platform):
    platform.check_page(page)
    original_count = page.locator(platform.response).count()
    composer.fill(prompt, timeout=UI_TIMEOUT_MS)
    page.locator(platform.send).click(timeout=UI_TIMEOUT_MS)
    result = page.wait_for_function(
        """({response, complete, originalCount}) => {
            const messages = document.querySelectorAll(response);
            if (messages.length <= originalCount) return false;
            const latest = messages[messages.length - 1];
            if (!latest.matches(complete) || !latest.getClientRects().length) return false;
            return latest.innerText.trim() || false;
        }""",
        arg={
            "response": platform.response,
            "complete": platform.completed_response,
            "originalCount": original_count,
        },
        timeout=ANSWER_TIMEOUT_MS,
    )
    try:
        platform.check_page(page)
        return result.json_value()
    finally:
        result.dispose()


def submit_question(page, composer, prompt):
    original_count = page.locator(ASSISTANT_MESSAGE).count()
    composer.fill(prompt, timeout=UI_TIMEOUT_MS)
    send = page.get_by_test_id("send-button").or_(
        page.get_by_role("button", name=re.compile(r"^Send( prompt| message)?$", re.I))
    ).first
    send.click(timeout=UI_TIMEOUT_MS)

    # Accept only a new assistant message with its own response controls.
    result = page.wait_for_function(
        """({message, guest, turn, copy, stop, originalCount}) => {
            const messages = document.querySelectorAll(message);
            if (messages.length <= originalCount) return false;
            const latest = messages[messages.length - 1];
            if (latest.matches(guest)) {
                if (!latest.hasAttribute('data-message-complete')) return false;
                const actions = latest.querySelector(':scope > [data-assistant-message-actions]');
                return actions?.previousElementSibling?.innerText.trim() || false;
            }
            const container = latest.closest(turn) || latest.closest('article');
            if (!container || !Array.from(container.querySelectorAll(copy)).some(
                button => !latest.contains(button)
            )) return false;
            const visible = element => element.getClientRects().length &&
                getComputedStyle(element).visibility === 'visible';
            if (Array.from(document.querySelectorAll(stop)).some(visible)) return false;
            return latest.innerText.trim() || false;
        }""",
        arg={
            "message": ASSISTANT_MESSAGE,
            "guest": GUEST_ASSISTANT,
            "turn": TURN,
            "copy": COPY_ACTION,
            "stop": STOP_ACTION,
            "originalCount": original_count,
        },
        timeout=ANSWER_TIMEOUT_MS,
    )
    try:
        return result.json_value()
    finally:
        result.dispose()


@contextmanager
def keep_claim_alive(task_id, claim_token, lease_seconds):
    stop = Event()

    def renew_until_stopped():
        with requests.Session() as client:
            while not stop.wait(lease_seconds / 3):
                try:
                    response = client.post(
                        f"{API_URL}/task/{task_id}/heartbeat",
                        json={"claim_token": claim_token},
                        timeout=min(5, lease_seconds / 3),
                    )
                    if response.status_code in (404, 409):
                        return
                    response.raise_for_status()
                except requests.RequestException:
                    # Retry during a brief outage. An expired claim cannot save an answer.
                    continue

    thread = Thread(target=renew_until_stopped, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def report_failure(client, task_id, claim_token, reason):
    try:
        response = client.post(
            f"{API_URL}/task/{task_id}/fail",
            json={"claim_token": claim_token, "error": reason},
            timeout=10,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        print(f"Could not report the task failure: {error}")


def process_questions(page, client, platform=None):
    composer = open_new_chat(page, platform)
    print("Waiting for questions...")
    while True:
        try:
            response = client.get(f"{API_URL}/next", timeout=10)
            response.raise_for_status()
            task = response.json()
        except requests.RequestException as error:
            print(f"Receiver unavailable: {error}")
            time.sleep(2)
            continue

        if task.get("status") == "idle":
            time.sleep(2)
            continue

        task_id = task.get("task_id")
        session_id = task.get("session_id")
        claim_token = task.get("claim_token")
        lease_seconds = task.get("lease_seconds")
        prompt = task.get("full_prompt") or task.get("prompt_for_ai")
        if not task_id or not claim_token or not isinstance(lease_seconds, (int, float)) or lease_seconds <= 0:
            raise RuntimeError("Receiver returned a question without a valid claim.")
        if not session_id or not isinstance(prompt, str) or not prompt.strip():
            report_failure(client, task_id, claim_token, "Receiver returned an invalid question.")
            continue

        with keep_claim_alive(task_id, claim_token, lease_seconds):
            try:
                answer = (
                    submit_configured_question(page, composer, prompt, platform)
                    if platform else submit_question(page, composer, prompt)
                )
                response = client.post(
                    f"{API_URL}/answer",
                    json={
                        "task_id": task_id,
                        "session_id": session_id,
                        "claim_token": claim_token,
                        "answer": answer,
                    },
                    timeout=30,
                )
                response.raise_for_status()
                print("Answer saved successfully.")
            except BrowserTimeout:
                reason = "The browser action or response exceeded its time limit."
                print(reason)
                report_failure(client, task_id, claim_token, reason)
            except requests.RequestException as error:
                # If the result was not committed, the claim expires and can be retried.
                print(f"Could not save the answer: {error}")

        # The receiver supplies session history. Reset the chat but keep the sign-in.
        composer = open_new_chat(page, platform)


def main():
    parser = argparse.ArgumentParser(description="Run the FreePromptBridge browser worker.")
    parser.add_argument("--login", action="store_true", help="Open the worker profile for sign-in.")
    parser.add_argument("--platform", type=Path, help="JSON file with the platform URL and CSS selectors.")
    args = parser.parse_args()
    try:
        platform = Platform.load(args.platform) if args.platform else None
    except (OSError, ValueError) as error:
        parser.error(f"Invalid platform configuration: {error}")
    profile = platform.profile_dir() if platform else PROFILE_DIR

    try:
        with sync_playwright() as playwright, requests.Session() as client:
            context = playwright.chromium.launch_persistent_context(profile, headless=False)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                if args.login:
                    page.goto(platform.url if platform else CHATGPT_URL, wait_until="domcontentloaded", timeout=UI_TIMEOUT_MS)
                    input("Sign in in Chromium, then press Enter here to save the profile. ")
                else:
                    process_questions(page, client, platform)
            finally:
                context.close()
    except KeyboardInterrupt:
        print("Worker stopped.")
    except (BrowserError, RuntimeError) as error:
        print(f"Worker stopped because the browser could not continue: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
