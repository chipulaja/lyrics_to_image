# Lyrics ➜ Image (FastAPI + LM Studio + ComfyUI)

Turn song lyrics into images using LM Studio for prompt generation and ComfyUI + Flux Kontext for image generation.

## Features
- Input lyrics, optional actor/concept and reference image.
- Preset dimensions (IG Feed 4:5, Story/Reel 9:16, Square, Landscape) or default.
- Uses LM Studio (OpenAI-compatible) to split lyrics into multiple prompts.
- ComfyUI workflow selection:
  - With reference image: automatically uses Flux Kontext workflow (`WORKFLOW_PATH_KONTEXT`).
  - Without reference image: uses Base workflow (`WORKFLOW_PATH_BASE`) or optional Krea workflow (`WORKFLOW_PATH_KREA`) based on UI selection.
- Saves everything (request, prompts, images) per run into `outputs/`.
- Also saves the raw LM Studio request/response for evaluation at `outputs/<run_id>/lm_studio_raw.json`.
- Persists ComfyUI-side artifacts per run for reproducibility/debugging: payloads, queue responses, history, and base workflow used.
- Web UI with progress, run history, and thumbnails.
- One-click `.bat` to run on Windows.
- Editable system prompt (via UI modal) with persistence to `outputs/system_prompt.txt`. Includes warning and "Load Default" button.
- Automatic system prompt selection: Base prompt for text-to-image; Kontext-specific prompt for image-to-image (when a reference image is used). Custom prompt overrides both.
- Fullscreen image viewer (lightbox) with next/previous and keyboard navigation.

## Prerequisites
- Python 3.10+
- LM Studio running with the OpenAI compatible server enabled (default `http://127.0.0.1:1234/v1`).
- ComfyUI running (default `http://127.0.0.1:8188`).
- Flux Kontext workflow and required models installed in ComfyUI.

## Quick Start
1. Copy `.env.example` to `.env` and adjust if needed.
2. Start LM Studio server (OpenAI API mode) and ComfyUI.
3. Run `run_app.bat`.
4. Open `http://127.0.0.1:8000`.

## Configuration (.env)
- Server
  - `HOST` (default `127.0.0.1`)
  - `PORT` (default `8000`)
- LM Studio
  - `LM_STUDIO_BASE_URL` (default `http://127.0.0.1:1234/v1`)
  - `LM_STUDIO_MODEL` (e.g., `qwen/qwen3-4b-2507`)
- ComfyUI
  - `COMFYUI_BASE_URL` (default `http://127.0.0.1:8188`)
  - `COMFYUI_DEFAULT_INPUT_SUBFOLDER` (optional; if you want to reference existing files under ComfyUI inputs/)
- Workflows
  - `WORKFLOW_PATH_KONTEXT` — used automatically when a reference image is present.
  - `WORKFLOW_PATH_BASE` — used when there is no reference image (base text-to-image).
  - `WORKFLOW_PATH_KREA` — optional alternative to Base; if unset or missing, app falls back to Base.
  - `WORKFLOW_PATH` — backward-compat alias used for Kontext if only this is present.
- Storage
  - `OUTPUTS_DIR` (default `outputs`)
  - `LOGS_DIR` (default `logs`)

## How It Works
- Backend: FastAPI.
- `LM Studio` generates structured prompts from your lyrics.
- `ComfyUI` renders each prompt using one of these workflows:
  - `app/workflows/flux_kontext_dev_basic.json` when a reference image is uploaded (Kontext, auto-enforced).
  - `app/workflows/flux_dev_checkpoint_example.json` when no reference image is uploaded (Base).
  - `app/workflows/flux_dev_krea.json` when no reference image is uploaded and you select Krea in the UI (optional). If unavailable, falls back to Base.
  The app injects your prompt, optional negative prompt, and the chosen width/height directly into the Base/Krea workflow.
- If you don't provide a reference image, a blank canvas file is still created and uploaded, though the base workflow doesn't depend on it.
- All artifacts are saved under `outputs/<run_id>/`.
 - System prompt logic:
   - If you set a custom system prompt from the UI, it is used for all generations.
   - Else, when a reference image is provided (Kontext), the app uses a Kontext-tailored system prompt (preserve identity/composition, controlled edits).
   - Else, it uses the Base storyboard-style system prompt.

## Folders
- `app/` — backend and UI files
- `app/workflows/` — ComfyUI workflow JSON (copied from your provided file)
- `outputs/` — generated runs with metadata and images

## History & Evaluation
- View previous runs in the UI (right panel), including prompts and thumbnails.
- Files on disk:
  - `outputs/<run_id>/request.json`
  - `outputs/<run_id>/prompts.json`
  - `outputs/<run_id>/lm_studio_raw.json`
  - `outputs/<run_id>/images/*.png`
  - `outputs/history.json` index of runs
  - ComfyUI artifacts (per run):
    - `outputs/<run_id>/comfyui_upload.json` — upload/canvas info.
    - `outputs/<run_id>/comfyui_workflow_base.json` — the base workflow JSON used before injection.
    - `outputs/<run_id>/comfyui_workflow_meta.json` — `{ "workflow_path": "..." }` metadata.
    - `outputs/<run_id>/comfyui_payload_XXX.json` — fully constructed payload sent to ComfyUI per prompt.
    - `outputs/<run_id>/comfyui_queue_XXX.json` — queue response (e.g., `prompt_id`).
    - `outputs/<run_id>/comfyui_history_XXX.json` — raw history object used to download images.

## Dimension Presets
- IG Feed 4:5 → 1024×1280
- Story/Reel 9:16 → 1080×1920
- Square 1:1 → 1024×1024
- Landscape 16:9 → 1920×1080

You can customize in the UI or via API.

## API
- `POST /api/generate` (multipart):
  - fields:
    - `lyrics` (text)
    - `dimension` (enum), `width`, `height`
    - `actor`, `concept`
    - `negative_prompt`
    - `seed` (int), `steps` (int), `cfg` (float), `sampler` (string)
    - `workflow` (string, optional): `base` | `krea`. If a reference image is provided, Kontext is enforced automatically.
    - `reference_image` (file, optional)
    - `prepared_ref` (string, optional): filename from `/api/prepare_reference` to reuse a prepared canvas.
    - `prepared_offset_x`, `prepared_offset_y` (int, optional): persisted for history/replay.
  - returns `{ job_id }`
- `GET /api/job/{job_id}`: progress and results
- `GET /api/history`: list past runs
 - `GET /api/system_prompt`: returns current prompt, whether it's custom, and both Base/Kontext defaults
 - `POST /api/system_prompt` (form `prompt`): set custom prompt (empty value resets to default)
 - `POST /api/prepare_reference` (image + sizing/options): returns a prepared reference placed on a canvas and a URL you can use in the UI
 - `GET /api/prepared/{filename}`: serve prepared reference image
 - `POST /api/render` (form): render images from existing or provided prompts
   - Provide either:
     - `prompts_json` (JSON array of strings), or
     - `source_job_id` (reuse prompts and defaults from a previous run)
   - Optional overrides: `dimension`, `width`, `height`, `negative_prompt`, `seed`, `steps`, `cfg`, `sampler`, `workflow`
   - returns `{ job_id }`

## Notes on Workflow Integration
- We inject prompts to the node `CLIPTextEncode` dynamically.
- We attempt to set base image via `LoadImage` node (uploaded to ComfyUI inputs). If your workflow expects `LoadImageOutput`, you can keep using it; we switch to `LoadImage` to support arbitrary images or blank canvases.
- You can replace the workflows via env; the code only modifies a few fields:
  - Positive text conditioning
  - Optional sampler/steps/cfg/seed
  - Base/reference image file
  - For the base (no-reference) workflows (Base/Krea), we additionally inject width/height and wire the negative prompt (if provided) to any `CLIPTextEncode` node titled "Negative".

## Troubleshooting
- Ensure ComfyUI has the models listed in the workflow (e.g., `flux1-dev-kontext_fp8_scaled.safetensors`, `clip_l.safetensors`, `t5xxl_fp8_e4m3fn_scaled.safetensors`, `ae.safetensors`).
- If LM Studio output isn't valid JSON, the backend falls back to a simple line-based split of lyrics.
- Check `logs/` for errors.

## License
MIT

## Third-Party Notices & Licenses
- See `THIRD_PARTY_NOTICES.md` for license references and attributions.
- The web UI also links to a human-readable page at `/static/third_party_notices.html`.

Note: This project integrates with third-party software and models (e.g., ComfyUI, LM Studio, Flux-related checkpoints). Ensure your usage complies with their respective licenses and terms. This documentation is provided for convenience and is not legal advice.
