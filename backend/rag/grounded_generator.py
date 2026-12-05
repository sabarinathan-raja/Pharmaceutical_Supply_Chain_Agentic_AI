
import os
from typing import Any, Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types


class GroundedGenerator:

    SYSTEM_PROMPT = """
You are a pharmaceutical regulatory evidence assistant.

STRICT RULES:
1. Answer using only the supplied evidence.
2. Never invent regulatory requirements or facts.
3. Every factual claim must include evidence citations such as [E1].
4. Use only the evidence IDs supplied in the context.
5. Clearly identify missing or conflicting evidence.
6. Do not declare a product counterfeit.
7. Do not approve product release or initiate recalls.
8. Human QA/Regulatory review is mandatory.
9. If evidence is insufficient, clearly say so.
10. Never create unsupported citations.
"""
    def __init__(
    self,
    generator: Callable[[str, str], str] | None = None,
    model: str | None = None,
    enable_gemini: bool = True,
    ):
        load_dotenv()

        self.model = model or os.getenv(
          "GEMINI_MODEL",
          "gemini-2.5-flash",
        )

        self.generator = generator
        self.client = None

        if self.generator is None and enable_gemini:
            api_key = os.getenv("GEMINI_API_KEY")

            if api_key:
               self.client = genai.Client(api_key=api_key)
               self.generator = self._generate_with_gemini
    
    def _generate_with_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        if self.client is None:
            raise RuntimeError("Gemini client is not configured.")

        response = self.client.models.generate_content(
            model=self.model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.1,
                max_output_tokens=2048,
            ),
        )

        answer = response.text

        if not answer or not answer.strip():
            raise RuntimeError("Gemini returned an empty response.")

        return answer.strip()

    def generate(
        self,
        query: str,
        evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:

        if not evidence:
            return {
                "status": "INSUFFICIENT_EVIDENCE",
                "answer": None,
                "evidence_ids": [],
            }

        evidence_text = []

        for index, item in enumerate(evidence, start=1):
            evidence_text.append(
                f"[E{index}]\n"
                f"Document: {item.get('document_id')}\n"
                f"Version: {item.get('version')}\n"
                f"Page: {item.get('page_number')}\n"
                f"Evidence: {item.get('text', '')}"
            )

        context = "\n\n".join(evidence_text)

        evidence_ids = [
            f"E{i}" for i in range(1, len(evidence) + 1)
        ]

        if self.generator is None:
            return {
                "status": "EVIDENCE_READY",
                "answer": None,
                "evidence_ids": evidence_ids,
                "message": (
                    "Evidence retrieved, but Gemini is not configured."
                ),
                "context": context,
            }

        try:
            answer = self.generator(
                self.SYSTEM_PROMPT,
                (
                    f"Question:\n{query}\n\n"
                    f"Approved Evidence:\n{context}\n\n"
                    "Answer the question using only this evidence. "
                    "Cite every factual claim using the exact evidence "
                    "IDs, for example [E1]. Do not invent evidence."
                ),
            )

            answer = str(answer).strip()

            if not answer:
                raise RuntimeError("Empty generated answer.")

            return {
                "status": "GENERATED",
                "answer": answer,
                "evidence_ids": evidence_ids,
            }

        except Exception as exc:
            return {
                "status": "GENERATION_FAILED",
                "answer": None,
                "evidence_ids": evidence_ids,
                "error": type(exc).__name__,
            }
