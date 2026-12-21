import os
import time
import requests

# FreePromptBridge receiver
BRAIN_URL = os.environ.get("PYAUTO_API_URL", "http://127.0.0.1:8000").rstrip("/")

POLL_INTERVAL = 2
REQUEST_TIMEOUT = 30
ANSWER_TIMEOUT = 300

# Latency statistics for this program session
total_latency_records = []


def format_time(seconds):
    """Format elapsed time in seconds."""
    return f"{seconds:.3f} seconds"


def ask_brain(question):
    """Send a question to Ubuntu and measure response latency."""

    if not question or not question.strip():
        print("Please enter a question.")
        return None

    # Start measuring total latency
    total_start = time.perf_counter()

    print("\nSending question to FreePromptBridge...")

    try:
        # -----------------------------------------
        # 1. Measure request submission latency
        # -----------------------------------------
        submit_start = time.perf_counter()

        response = requests.post(
            f"{BRAIN_URL}/ask",
            json={"prompt": question},
            timeout=REQUEST_TIMEOUT,
        )

        response.raise_for_status()
        task = response.json()

        submit_latency = time.perf_counter() - submit_start

        task_id = task.get("task_id")

        if task_id is None:
            print("Error: Brain did not return a task ID.")
            return None

        print(f"Task ID: {task_id}")
        print(f"Submission latency: {format_time(submit_latency)}")
        print("Waiting for the browser worker to return an answer...")

        # -----------------------------------------
        # 2. Measure AI processing and polling time
        # -----------------------------------------
        processing_start = time.perf_counter()
        deadline = processing_start + ANSWER_TIMEOUT

        while (remaining := deadline - time.perf_counter()) > 0:
            try:
                result = requests.get(
                    f"{BRAIN_URL}/task/{task_id}",
                    timeout=min(REQUEST_TIMEOUT, remaining),
                )
            except (requests.ConnectionError, requests.Timeout):
                # The receiver may restart while the task remains queued in SQLite.
                time.sleep(max(0, min(POLL_INTERVAL, deadline - time.perf_counter())))
                continue

            result.raise_for_status()
            task_status = result.json()

            status = task_status.get("status")

            if status == "completed":
                answer = task_status.get("answer", "").strip()

                processing_latency = (
                    time.perf_counter() - processing_start
                )

                total_latency = time.perf_counter() - total_start

                print("\n" + "=" * 55)
                print("ANSWER FROM FREEPROMPTBRIDGE")
                print("=" * 55)

                if answer:
                    print(answer)
                else:
                    print("The task completed, but the answer is empty.")

                print("\n" + "-" * 55)
                print("LATENCY REPORT")
                print("-" * 55)

                print(
                    f"Submission latency : "
                    f"{format_time(submit_latency)}"
                )
                print(
                    f"Processing latency : "
                    f"{format_time(processing_latency)}"
                )
                print(
                    f"Total latency      : "
                    f"{format_time(total_latency)}"
                )
                print(
                    f"Response length    : "
                    f"{len(answer)} characters"
                )

                print("=" * 55)

                # Record successful requests for session statistics
                total_latency_records.append(total_latency)

                return answer

            if status in ("failed", "error"):
                print("The brain failed to process the question.")
                print(task_status.get("error", "No failure details were returned."))
                return None

            time.sleep(max(0, min(POLL_INTERVAL, deadline - time.perf_counter())))

        total_latency = time.perf_counter() - total_start

        print("\nTimed out waiting for the answer.")
        print(f"Task ID: {task_id}")
        print(f"Elapsed time: {format_time(total_latency)}")

        return None

    except requests.RequestException as error:
        total_latency = time.perf_counter() - total_start

        print(f"Could not communicate with FreePromptBridge: {error}")
        print(f"Elapsed time: {format_time(total_latency)}")
        print("Check that the FastAPI server is running.")

        return None


def show_latency_statistics():
    """Display latency statistics for successful requests."""

    if not total_latency_records:
        print("\nNo successful requests to calculate statistics.")
        return

    average_latency = (
        sum(total_latency_records) / len(total_latency_records)
    )

    print("\n" + "=" * 55)
    print("SESSION LATENCY STATISTICS")
    print("=" * 55)
    print(f"Successful requests : {len(total_latency_records)}")
    print(f"Average latency     : {format_time(average_latency)}")
    print(f"Fastest response    : {format_time(min(total_latency_records))}")
    print(f"Slowest response    : {format_time(max(total_latency_records))}")
    print("=" * 55)


def main():
    print("=" * 55)
    print("PERSONAL AI ASSISTANT")
    print("Using FreePromptBridge")
    print("Type 'stats' to view latency statistics.")
    print("Type 'exit' to quit.")
    print("=" * 55)

    while True:
        try:
            question = input("\nYou: ").strip()

            if question.lower() in ("exit", "quit"):
                show_latency_statistics()
                print("Assistant stopped.")
                break

            if question.lower() == "stats":
                show_latency_statistics()
                continue

            if not question:
                continue

            ask_brain(question)

        except (EOFError, KeyboardInterrupt):
            show_latency_statistics()
            print("\nAssistant stopped.")
            break


if __name__ == "__main__":
    main()