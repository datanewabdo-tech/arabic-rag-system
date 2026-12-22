"""One direct request to the running vLLM: does enable_thinking=false suppress thinking?

Runs in the api container, bypasses the app pipeline entirely (no DB, no cache writes).
Prints no environment values, only booleans, counts and the visible content.
"""

import httpx
import torch

print("torch.cuda.is_available in api container:", torch.cuda.is_available())
print("torch.version.cuda:", torch.version.cuda)

base = __import__("os").environ["LLM_BASE_URL"].rstrip("/")
model = __import__("os").environ["LLM_MODEL"]
r = httpx.post(
    f"{base}/chat/completions",
    json={
        "model": model,
        "messages": [{"role": "user", "content": "What is 17*23? Reply with the number only."}],
        "max_tokens": 300,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    },
    timeout=120,
)
d = r.json()
choice = d["choices"][0]
msg = choice["message"]
content = msg.get("content") or ""
reasoning = msg.get("reasoning_content") or ""
print("status:", r.status_code)
print("finish_reason:", choice.get("finish_reason"))
print("reasoning_content chars:", len(reasoning))
print("content chars:", len(content))
print("'think' in output:", "think" in (content + reasoning).lower())
print("content[:200]:", content[:200].replace("\n", " "))
