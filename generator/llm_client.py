"""
llm_client.py — Abstraction commune pour tous les LLMs testés.

Modèles supportés :
  - gpt4       : OpenAI GPT-4o
  - claude     : Anthropic Claude 3.5 Sonnet
  - mistral    : Mistral Large
  - llama      : LLaMA 3 70B via Groq ou Ollama
"""

import os
import time
import json
import requests
from dotenv import load_dotenv

load_dotenv()

TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))
MAX_TOKENS  = int(os.getenv("LLM_MAX_TOKENS", "4096"))


class LLMResponse:
    """Réponse standardisée d'un LLM."""
    def __init__(self, content: str, input_tokens: int, output_tokens: int,
                 latency_s: float, model: str):
        self.content       = content
        self.input_tokens  = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens  = input_tokens + output_tokens
        self.latency_s     = latency_s
        self.model         = model

    def __str__(self):
        return self.content


class LLMClient:
    """Client LLM interchangeable selon le modèle choisi."""

    SUPPORTED = ["gpt4", "claude", "mistral", "llama"]

    def __init__(self, model_name: str):
        if model_name not in self.SUPPORTED:
            raise ValueError(
                f"Modèle '{model_name}' non supporté. "
                f"Choisir parmi : {self.SUPPORTED}"
            )
        self.model_name = model_name
        self._init_client()

    # ------------------------------------------------------------------
    # Initialisation des clients SDK
    # ------------------------------------------------------------------

    def _init_client(self):
        if self.model_name == "gpt4":
            from openai import OpenAI
            self._client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
            self._model  = os.getenv("OPENAI_MODEL", "gpt-4o")

        elif self.model_name == "claude":
            import anthropic
            self._client = anthropic.Anthropic(
                api_key=os.getenv("ANTHROPIC_API_KEY")
            )
            self._model  = os.getenv(
                "ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022"
            )

        elif self.model_name == "mistral":
            from mistralai import Mistral
            self._client = Mistral(
                api_key=os.getenv("MISTRAL_API_KEY")
            )
            self._model  = os.getenv("MISTRAL_MODEL", "mistral-large-latest")

        elif self.model_name == "llama":
            provider = os.getenv("LLAMA_PROVIDER", "groq")
            if provider == "groq":
                from openai import OpenAI
                self._client = OpenAI(
                    api_key=os.getenv("GROQ_API_KEY"),
                    base_url="https://api.groq.com/openai/v1"
                )
                self._model = "llama-3.3-70b-versatile"
            else:
                # Ollama — interface compatible OpenAI
                from openai import OpenAI
                self._client = OpenAI(
                    api_key="ollama",
                    base_url=os.getenv(
                        "OLLAMA_BASE_URL", "http://localhost:11434/v1"
                    )
                )
                self._model = "llama3:70b"

    # ------------------------------------------------------------------
    # Méthode principale : complete()
    # ------------------------------------------------------------------

    def complete(self, prompt: str, system: str = None,
                 retries: int = 3) -> LLMResponse:
        """
        Envoie un prompt au LLM et retourne une LLMResponse standardisée.
        Gère les erreurs de débit (rate-limit) avec backoff exponentiel.
        """
        for attempt in range(retries):
            try:
                t0 = time.time()
                resp = self._call_api(prompt, system)
                latency = time.time() - t0
                resp.latency_s = latency
                return resp
            except Exception as exc:
                if attempt < retries - 1:
                    wait = 2 ** attempt
                    print(f"[LLM] Erreur ({exc}), retry dans {wait}s…")
                    time.sleep(wait)
                else:
                    raise

    def _call_api(self, prompt: str, system: str) -> LLMResponse:
        sys_msg = system or (
            "Tu es un expert en architecture microservices et en "
            "génération de code Python. Réponds de manière précise, "
            "structurée et directement utilisable."
        )

        if self.model_name in ("gpt4", "llama"):
            return self._call_openai_compat(prompt, sys_msg)
        elif self.model_name == "claude":
            return self._call_claude(prompt, sys_msg)
        elif self.model_name == "mistral":
            return self._call_mistral(prompt, sys_msg)

    def _call_openai_compat(self, prompt, system) -> LLMResponse:
        t0 = time.time()
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user",   "content": prompt},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        )
        content = resp.choices[0].message.content
        usage   = resp.usage
        return LLMResponse(
            content=content,
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
            latency_s=time.time() - t0,
            model=self._model,
        )

    def _call_claude(self, prompt, system) -> LLMResponse:
        t0 = time.time()
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            temperature=TEMPERATURE,
        )
        content = resp.content[0].text
        usage   = resp.usage
        return LLMResponse(
            content=content,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_s=time.time() - t0,
            model=self._model,
        )

    def _call_mistral(self, prompt, system) -> LLMResponse:
        t0 = time.time()
        resp = self._client.chat.complete(
            model=self._model,
            messages=[
                {"role": "system",  "content": system},
                {"role": "user",    "content": prompt},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
        )
        content = resp.choices[0].message.content
        usage   = resp.usage
        return LLMResponse(
            content=content,
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
            latency_s=time.time() - t0,
            model=self._model,
        )

    # ------------------------------------------------------------------
    # Utilitaires
    # ------------------------------------------------------------------

    def extract_json(self, response: LLMResponse) -> dict:
        """Extrait le premier bloc JSON valide de la réponse LLM."""
        text = response.content
        # Cherche un bloc ```json ... ```
        if "```json" in text:
            start = text.index("```json") + 7
            end   = text.index("```", start)
            text  = text[start:end].strip()
        elif "```" in text:
            start = text.index("```") + 3
            end   = text.index("```", start)
            text  = text[start:end].strip()
        return json.loads(text)

    def extract_yaml(self, response: LLMResponse) -> str:
        """Extrait le premier bloc YAML valide de la réponse LLM."""
        text = response.content
        if "```yaml" in text:
            start = text.index("```yaml") + 7
            end   = text.index("```", start)
            return text[start:end].strip()
        elif "```" in text:
            start = text.index("```") + 3
            end   = text.index("```", start)
            return text[start:end].strip()
        return text.strip()

    def extract_python(self, response: LLMResponse) -> str:
        """Extrait le premier bloc Python de la réponse LLM."""
        text = response.content
        if "```python" in text:
            start = text.index("```python") + 9
            end   = text.index("```", start)
            return text[start:end].strip()
        elif "```" in text:
            start = text.index("```") + 3
            end   = text.index("```", start)
            return text[start:end].strip()
        return text.strip()
