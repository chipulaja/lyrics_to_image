import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..config import COMFYUI_BASE_URL, COMFYUI_DEFAULT_INPUT_SUBFOLDER


class ComfyUIClient:
    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = base_url or COMFYUI_BASE_URL

    async def upload_image(self, file_path: Path) -> str:
        """Upload an image to ComfyUI inputs/; returns the stored filename."""
        url = f"{self.base_url}/upload/image"
        filename = file_path.name
        files = {"image": (filename, file_path.read_bytes(), "application/octet-stream")}
        data = {"subfolder": COMFYUI_DEFAULT_INPUT_SUBFOLDER, "overwrite": "true"}
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(url, data=data, files=files)
            r.raise_for_status()
            res = r.json()
            return res.get("name", filename)

    async def queue_prompt(self, workflow: Dict[str, Any]) -> str:
        url = f"{self.base_url}/prompt"
        payload = {"prompt": workflow}
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            res = r.json()
            return res["prompt_id"]

    async def get_history(self, prompt_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/history/{prompt_id}"
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.get(url)
            r.raise_for_status()
            return r.json()

    async def download_images(self, history: Dict[str, Any], target_dir: Path) -> List[str]:
        """Downloads images referenced in a prompt history. Returns relative file paths saved."""
        saved: List[str] = []
        # History structure: { prompt_id: { 'outputs': { node_id: { 'images': [ {filename, subfolder, type}, ...] } } } }
        for prompt_id, detail in history.items():
            outputs = detail.get("outputs", {})
            for node_id, node_out in outputs.items():
                images = node_out.get("images", [])
                for img in images:
                    filename = img.get("filename")
                    subfolder = img.get("subfolder", "")
                    type_ = img.get("type", "output")
                    if not filename:
                        continue
                    # Fetch via /view
                    params = {"filename": filename, "subfolder": subfolder, "type": type_}
                    url = f"{self.base_url}/view"
                    async with httpx.AsyncClient(timeout=120) as client:
                        r = await client.get(url, params=params)
                        r.raise_for_status()
                        # Save
                        out_path = target_dir / filename
                        out_path.write_bytes(r.content)
                        saved.append(out_path.as_posix())
        return saved


def apply_text_and_image(workflow: Dict[str, Any], prompt_text: str, image_filename: Optional[str]) -> Dict[str, Any]:
    """
    Modify a ComfyUI workflow JSON to inject text for CLIPTextEncode and use LoadImage for base/reference image.
    - Set the first CLIPTextEncode node's inputs.text to prompt_text.
    - If image_filename is provided, ensure there is a node with class_type LoadImage and set its image to image_filename.
      If the workflow contains LoadImageOutput, convert to LoadImage using the same key.
    """
    wf = json.loads(json.dumps(workflow))  # deep copy

    # Inject positive prompt into first CLIPTextEncode
    clip_nodes = [k for k, v in wf.items() if v.get("class_type") == "CLIPTextEncode"]
    if clip_nodes:
        node_key = clip_nodes[0]
        wf[node_key].setdefault("inputs", {})["text"] = prompt_text

    # Attempt to set/convert base image node
    if image_filename:
        # Prefer converting LoadImageOutput to LoadImage
        load_nodes = [k for k, v in wf.items() if v.get("class_type") in ("LoadImage", "LoadImageOutput")]
        if load_nodes:
            nkey = load_nodes[0]
            wf[nkey]["class_type"] = "LoadImage"
            wf[nkey].setdefault("inputs", {})["image"] = image_filename
    return wf


def apply_text_size_base_flux(
    workflow: Dict[str, Any],
    positive_text: str,
    negative_text: str | None,
    width: int,
    height: int,
) -> Dict[str, Any]:
    """
    Modify a base Flux workflow (no reference image) to inject:
      - Positive text (first CLIPTextEncode)
      - Negative text (any CLIPTextEncode with title containing 'Negative')
      - Latent size on EmptySD3LatentImage
    """
    wf = json.loads(json.dumps(workflow))  # deep copy

    # Positive prompt: first CLIPTextEncode
    for k, v in wf.items():
        if v.get("class_type") == "CLIPTextEncode":
            wf[k].setdefault("inputs", {})["text"] = positive_text
            break

    # Negative prompt: any CLIPTextEncode with 'Negative' in title
    if negative_text is not None:
        for k, v in wf.items():
            if v.get("class_type") == "CLIPTextEncode":
                title = (v.get("_meta", {}).get("title") or "").lower()
                if "negative" in title:
                    wf[k].setdefault("inputs", {})["text"] = negative_text
                    break

    # Latent size
    for k, v in wf.items():
        if v.get("class_type") in ("EmptySD3LatentImage", "EmptyLatentImage"):
            wf[k].setdefault("inputs", {})["width"] = int(width)
            wf[k]["inputs"]["height"] = int(height)
            break

    return wf
