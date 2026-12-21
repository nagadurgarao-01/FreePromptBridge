import tiktoken
import requests
import time

API_URL = "http://127.0.0.1:8000"

# GPT-style tokenizer for estimating token counts.
encoding = tiktoken.get_encoding("cl100k_base")


def make_test_prompt(target_tokens):
    """
    Generate a prompt of approximately the requested token size.
    Token counts are estimates for this tokenizer.
    """
    base_text = (
        "Explain the importance of artificial intelligence in education. "
        "Discuss personalized learning, automated assessment, accessibility, "
        "privacy, limitations, and practical examples. "
    )

    prompt = ""

    while len(encoding.encode(prompt)) < target_tokens:
        prompt += base_text

    return prompt


def submit_test(target_tokens):
    prompt = make_test_prompt(target_tokens)
    actual_tokens = len(encoding.encode(prompt))

    print(f"\nTarget: {target_tokens:,} tokens")
    print(f"Estimated input: {actual_tokens:,} tokens")
    print(f"Characters: {len(prompt):,}")

    try:
        response = requests.post(
            f"{API_URL}/ask",
            json={"prompt": prompt},
            timeout=30,
        )

        response.raise_for_status()
        result = response.json()

        print("API accepted the prompt.")
        print("Session:", result.get("session_id"))

        return result

    except requests.RequestException as error:
        print("API submission failed:", error)
        return None


if __name__ == "__main__":
    for target in [1000, 2000, 4000, 8000, 16000, 32000]:
        result = submit_test(target)

        if result is None:
            break

        print(
            "The prompt has been queued. "
            "Check whether the browser worker processes it successfully."
        )

        # Allow time for the worker to process before submitting another.
        input("Press Enter after checking the result to continue...")