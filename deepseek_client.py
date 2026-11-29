import httpx, json, re

class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def chat(self, messages: list, temperature: float = 0.85, max_tokens: int = 2048) -> str:
        url = self.base_url + "/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(url, headers=headers, json=body)
        if r.status_code != 200:
            raise RuntimeError(f"DeepSeek {r.status_code}: {r.text[:300]}")
        data = r.json()
        content = data["choices"][0]["message"]["content"] or ""
        # strip <think>...</think> blocks (deepseek-reasoner)
        content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()
        return content
