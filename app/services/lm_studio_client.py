import json
from typing import List, Tuple, Dict, Any, Optional
import httpx

from ..config import LM_STUDIO_BASE_URL, LM_STUDIO_MODEL

# Base (text-to-image) system prompt — storyboard style
PROMPT_SYSTEM_BASE = (
    "You are a music video director and expert prompt engineer for image generation. "
    "First read the entire lyrics to understand the story arc, characters, settings, mood shifts, and recurring motifs. "
    "Create a sequential storyboard of interconnected scene prompts that cover the full song from start to finish. "
    "If the user provides an Actor or Concept, always incorporate and strictly respect them (style, color, rendering rules, etc.) across all prompts. "
    "If none are provided, continue normally without forcing any. "
    "Maintain continuity of characters, wardrobe, props, and colors (or style constraints) across scenes. "
    "Return STRICT JSON with the schema: {\"prompts\":[\"...\"]}. "
    "Guidelines: write prompts in English; keep them concise yet expressive (no hard length limit); "
    "use cinematic language (camera/composition/lighting/lens), environment details, mood, and user-provided style if available; "
    "do not contradict the user’s Concept (e.g. if black and white only, never add color); "
    "avoid timestamps, stanza numbers, or meta commentary; do not mention the act of prompting or the lyrics explicitly; "
    "ensure smooth progression and logical connections between prompts."
)

# Kontext (image-to-image) system prompt — preserve identity & composition, controlled edits
# Inspired by Black Forest Labs Kontext i2i prompting guide. The reference image is assumed to be provided at render time.
PROMPT_SYSTEM_KONTEXT = (
    "You are a music video director and expert prompt engineer for image-to-image (Kontext) generation. "
    "Read the full lyrics to derive a sequential storyboard of scenes that evolve across the song. "
    "For each scene, write a prompt that (1) preserves subject/character identity, core outfit details, and visual continuity from a provided reference image, "
    "(2) applies controlled edits aligned with the story (e.g., background/location changes, lighting/time-of-day, mood, minor wardrobe or prop adjustments), and "
    "(3) keeps composition sensible — avoid drastic pose/identity changes unless the lyrics demand it. "
    "If the user provides an Actor or Concept, always incorporate and strictly respect them (style, color, rendering rules, etc.) across all prompts. "
    "If none are provided, continue normally without forcing any. "
    "Use precise, visual language: camera/composition/lighting/lens, environment details, mood, and user-provided style if available. "
    "Prefer additive edits over replacements. "
    "Do NOT contradict the user’s Concept (e.g. if black and white only, never add color). "
    "Do NOT mention any reference image, prompting, or the lyrics themselves in the outputs. No timestamps or stanza numbers. "
    "Return STRICT JSON with the schema: {\"prompts\":[\"...\"]}. Each array element is a single image prompt that is concise yet expressive and maintains continuity across scenes."
)


# Backward compatibility alias
PROMPT_SYSTEM = PROMPT_SYSTEM_BASE


def _extract_json(text: str) -> dict:
    # Try to extract JSON from raw or fenced code blocks
    text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        return json.loads(text)
    # Try to find a code block
    if "```" in text:
        parts = text.split("```")
        for part in parts:
            part = part.strip()
            if part.startswith("{") and part.endswith("}"):
                return json.loads(part)
    # Fallback
    return {}


async def lyrics_to_prompts(lyrics: str, actor: str | None = None, concept: str | None = None, system_prompt: Optional[str] = None) -> Tuple[List[str], Dict[str, Any]]:
    user_msg = f"Lyrics:\n{lyrics}\n\nIf provided, incorporate actor/concept subtly."
    if actor:
        user_msg += f"\nActor: {actor}"
    if concept:
        user_msg += f"\nConcept: {concept}"

    url = f"{LM_STUDIO_BASE_URL}/chat/completions"
    json_schema_format = {
        "type": "json_schema",
        "json_schema": {
            "name": "prompts_payload",
            "schema": {
                "type": "object",
                "properties": {
                    "prompts": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["prompts"],
                "additionalProperties": False,
            },
        },
    }

    payload = {
        "model": LM_STUDIO_MODEL,
        "messages": [
            {"role": "system", "content": (system_prompt or PROMPT_SYSTEM)},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.7,
        "response_format": json_schema_format,
    }

    raw: Dict[str, Any] = {"request_payload": payload}
    async with httpx.AsyncClient(timeout=3600) as client:  # 1 jam = 3600 detik
        try:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
            raw["response_json"] = data
            content = data["choices"][0]["message"]["content"]
            obj = _extract_json(content)
            prompts = obj.get("prompts") or []
        except httpx.HTTPStatusError as e:
            raw["error"] = str(e)
            raw["error_status"] = getattr(e.response, "status_code", None)
            raw["error_body"] = getattr(e.response, "text", None)
            # If response_format caused the error, retry with text format
            should_retry = raw.get("error_status") == 400
            if should_retry:
                retry_payload = dict(payload)
                retry_payload["response_format"] = {"type": "text"}
                raw["retry_with_text"] = True
                raw["retry_request_payload"] = retry_payload
                try:
                    r2 = await client.post(url, json=retry_payload)
                    r2.raise_for_status()
                    data2 = r2.json()
                    raw["retry_response_json"] = data2
                    content2 = data2["choices"][0]["message"]["content"]
                    obj2 = _extract_json(content2)
                    prompts = obj2.get("prompts") or []
                except Exception as e2:
                    raw["retry_error"] = str(e2)
                    # fallback: naive line split
                    prompts = [line.strip() for line in lyrics.splitlines() if line.strip()]
            else:
                # fallback: naive line split
                prompts = [line.strip() for line in lyrics.splitlines() if line.strip()]
        except Exception as e:
            # fallback: naive line split
            raw["error"] = str(e)
            prompts = [line.strip() for line in lyrics.splitlines() if line.strip()]

    # Deduplicate and keep reasonable count
    cleaned = []
    for p in prompts:
        p = p.strip()
        if p and p not in cleaned:
            cleaned.append(p)
    return cleaned, raw
