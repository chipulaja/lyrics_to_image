# Third-Party Notices & Licenses

This project integrates with third-party software and models. Please review and comply with their licenses and terms when using, distributing, or deploying this project.

## ComfyUI
- Project: ComfyUI
- Repo: https://github.com/comfyanonymous/ComfyUI
- License: GPLv3 — https://github.com/comfyanonymous/ComfyUI/blob/master/LICENSE
- Notes: This app calls ComfyUI over HTTP and does not redistribute it.

## LM Studio
- Product: LM Studio
- Website: https://lmstudio.ai/
- Terms: https://lmstudio.ai/terms • Privacy: https://lmstudio.ai/privacy
- Notes: This app uses the OpenAI-compatible local server exposed by LM Studio.

## Flux / Related Models
Models referenced by the example workflows are not distributed with this project. Their licenses vary by source and version. Ensure you have the right to use the specific checkpoints you load.
- Example sources: Hugging Face (https://huggingface.co/)
- Black Forest Labs / FLUX.1 variants: see each model card for license and usage terms.

## Python Dependencies
Packages are listed in `requirements.txt`. Each package is licensed separately by its authors. Refer to their PyPI pages or repositories for license details.

## Attribution
- Image generation powered by ComfyUI and model checkpoints in your ComfyUI installation.
- Prompt generation powered by LM Studio (OpenAI-compatible server).
- This project code is MIT-licensed; third-party components retain their respective licenses.

## Distribution Compliance Checklist (non-exhaustive)
- If you bundle or modify ComfyUI → comply with GPLv3 obligations (e.g., provide source of modifications).
- If you use proprietary or restricted models → adhere to their model card license (e.g., non-commercial restrictions).
- If you deploy this app publicly → include this file and link to third-party licenses in the UI.
