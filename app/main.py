import io
import json
import asyncio
import threading
import time
import uuid
import hashlib
import shutil
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, ImageStat

from .config import OUTPUTS_DIR, WORKFLOW_PATH, WORKFLOW_PATH_BASE, WORKFLOW_PATH_KONTEXT, WORKFLOW_PATH_KREA, LM_STUDIO_BASE_URL
from .models import DimensionPreset, JobInfo, JobStatus
from .history import create_job, update_job, get_job, append_history, read_history
from .services.lm_studio_client import (
    lyrics_to_prompts,
    PROMPT_SYSTEM as DEFAULT_PROMPT_SYSTEM,
    PROMPT_SYSTEM_BASE,
    PROMPT_SYSTEM_KONTEXT,
)
from .services.comfyui_client import ComfyUIClient, apply_text_and_image, apply_text_size_base_flux

app = FastAPI(title="Lyrics to Image")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


def dim_to_size(preset: DimensionPreset) -> tuple[int, int]:
    if preset == DimensionPreset.ig_feed:
        return 1024, 1280
    if preset == DimensionPreset.ig_story:
        return 1080, 1920
    if preset == DimensionPreset.square:
        return 1024, 1024
    if preset == DimensionPreset.landscape:
        return 1920, 1080
    return 1024, 1024


# -------- System Prompt (LM Studio) --------
# Keep a runtime-adjustable system prompt to avoid editing code or env
SYSTEM_PROMPT_CUSTOM: Optional[str] = None
PROMPT_FILE = OUTPUTS_DIR / "system_prompt.txt"

# Load persisted custom prompt on startup if exists
try:
    if PROMPT_FILE.exists():
        SYSTEM_PROMPT_CUSTOM = PROMPT_FILE.read_text(encoding="utf-8").strip() or None
except Exception:
    SYSTEM_PROMPT_CUSTOM = None

@app.get("/api/system_prompt")
def api_get_system_prompt():
    prompt = SYSTEM_PROMPT_CUSTOM if SYSTEM_PROMPT_CUSTOM else DEFAULT_PROMPT_SYSTEM
    return JSONResponse({
        "prompt": prompt,
        "is_custom": SYSTEM_PROMPT_CUSTOM is not None,
        # Back-compat default (Base)
        "default_prompt": DEFAULT_PROMPT_SYSTEM,
        # Explicit defaults for both modes
        "default_prompt_base": PROMPT_SYSTEM_BASE,
        "default_prompt_kontext": PROMPT_SYSTEM_KONTEXT,
    })


@app.post("/api/system_prompt")
def api_set_system_prompt(prompt: Optional[str] = Form(None)):
    global SYSTEM_PROMPT_CUSTOM
    val = (prompt or "").strip() if prompt is not None else ""
    SYSTEM_PROMPT_CUSTOM = val or None
    # Persist to file (save if custom; remove if reset)
    try:
        PROMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
        if SYSTEM_PROMPT_CUSTOM:
            PROMPT_FILE.write_text(SYSTEM_PROMPT_CUSTOM, encoding="utf-8")
        else:
            if PROMPT_FILE.exists():
                PROMPT_FILE.unlink()
    except Exception:
        pass
    out = {
        "prompt": SYSTEM_PROMPT_CUSTOM if SYSTEM_PROMPT_CUSTOM else DEFAULT_PROMPT_SYSTEM,
        "is_custom": SYSTEM_PROMPT_CUSTOM is not None,
    }
    return JSONResponse(out)


@app.get("/")
def index():
    return HTMLResponse((static_dir / "index.html").read_text(encoding="utf-8"))


@app.get("/api/history")
def api_history():
    return JSONResponse(read_history())


@app.get("/api/history/{job_id}")
def api_history_detail(job_id: str):
    """Return detailed info for a past run, including prompts and request if available."""
    run_dir = OUTPUTS_DIR / job_id
    if not run_dir.exists() or not run_dir.is_dir():
        return JSONResponse({"error": "not_found"}, status_code=404)
    out: dict = {"job_id": job_id}
    # Read prompts
    prompts_path = run_dir / "prompts.json"
    if prompts_path.exists():
        try:
            out["prompts"] = json.loads(prompts_path.read_text(encoding="utf-8"))
        except Exception:
            out["prompts"] = []
    else:
        out["prompts"] = []
    # Read request
    req_path = run_dir / "request.json"
    if req_path.exists():
        try:
            out["request"] = json.loads(req_path.read_text(encoding="utf-8"))
        except Exception:
            out["request"] = {}
    else:
        out["request"] = {}
    # Fallback: infer reference fields from files in the job folder for older runs
    try:
        req_obj = out.get("request") or {}
        ref_fn = req_obj.get("reference_filename")
        pref = req_obj.get("prepared_ref")
        if not ref_fn:
            for p in run_dir.iterdir():
                if p.is_file() and p.name.startswith("ref_"):
                    ref_fn = p.name
                    req_obj["reference_filename"] = ref_fn
                    # If this was copied from prepared folder, we can also infer prepared_ref
                    if not pref and ref_fn.startswith("ref_prepared_"):
                        req_obj["prepared_ref"] = ref_fn[4:]
                    break
        out["request"] = req_obj
    except Exception:
        pass
    # Add created_at/num_prompts/images from history for convenience
    out.setdefault("images", [])
    for h in read_history():
        if h.get("job_id") == job_id:
            out["created_at"] = h.get("created_at")
            out["num_prompts"] = h.get("num_prompts")
            if isinstance(h.get("images"), list):
                out["images"] = h.get("images")
            break
    return JSONResponse(out)


@app.get("/api/job/{job_id}")
def api_job(job_id: str):
    job = get_job(job_id)
    if not job:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return JSONResponse(job)


@app.get("/api/image/{job_id}/{filename}")
def get_image(job_id: str, filename: str):
    path = OUTPUTS_DIR / job_id / filename
    if not path.exists():
        return JSONResponse({"error": "not_found"}, status_code=404)
    return FileResponse(path)


# ---------- Reference preparation helpers & endpoints ----------
def _edge_average_color(img: Image.Image) -> tuple[int, int, int]:
    """Compute an average color from the image border (top/bottom/left/right)."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    # 1px border strips
    top = img.crop((0, 0, w, 1))
    bottom = img.crop((0, h - 1, w, h))
    left = img.crop((0, 0, 1, h))
    right = img.crop((w - 1, 0, w, h))
    # Concatenate into a single image for stats
    border_h = 1 + 1 + h + h
    border_img = Image.new("RGB", (w, border_h))
    y = 0
    border_img.paste(top, (0, y)); y += 1
    border_img.paste(bottom, (0, y)); y += 1
    # Resize left/right to match width for equal weighting
    left_wide = left.resize((w, h), Image.NEAREST)
    right_wide = right.resize((w, h), Image.NEAREST)
    border_img.paste(left_wide, (0, y)); y += h
    border_img.paste(right_wide, (0, y))
    stat = ImageStat.Stat(border_img)
    r, g, b = [int(x) for x in stat.mean[:3]]
    return r, g, b


def _prepare_reference_to_canvas(img: Image.Image, target_w: int, target_h: int, offset_x: int = 0, offset_y: int = 0) -> Image.Image:
    """Resize preserving aspect and pad with edge color to target size.
    offset_x/offset_y shift the image from center in target pixels (positive = move right/down)."""
    edge_color = _edge_average_color(img)
    # Fit image
    w, h = img.size
    scale = min(target_w / w, target_h / h)
    new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
    img_resized = img.resize(new_size, Image.LANCZOS)
    # Create canvas and paste centered
    canvas = Image.new("RGB", (target_w, target_h), color=edge_color)
    offset = ((target_w - new_size[0]) // 2 + int(offset_x), (target_h - new_size[1]) // 2 + int(offset_y))
    canvas.paste(img_resized, offset)
    return canvas


@app.post("/api/prepare_reference")
async def api_prepare_reference(
    image: UploadFile = File(...),
    dimension: Optional[str] = Form(None),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
    offset_x: Optional[int] = Form(0),
    offset_y: Optional[int] = Form(0),
):
    # Determine target size
    if not width or not height:
        try:
            dp = DimensionPreset(dimension) if dimension else DimensionPreset.default
        except Exception:
            dp = DimensionPreset.default
        target_w, target_h = dim_to_size(dp)
    else:
        target_w, target_h = int(width), int(height)

    # Load image and prepare
    img_bytes = await image.read()
    img = Image.open(io.BytesIO(img_bytes))
    prepared = _prepare_reference_to_canvas(img, target_w, target_h, offset_x or 0, offset_y or 0)

    # Save under outputs/prepared
    prep_dir = OUTPUTS_DIR / "prepared"
    prep_dir.mkdir(parents=True, exist_ok=True)
    safe_name = image.filename.replace("/", "_").replace("\\", "_")
    out_name = f"prepared_{time.strftime('%Y%m%d-%H%M%S')}_{safe_name}.png"
    out_path = prep_dir / out_name
    prepared.save(out_path)

    return JSONResponse({
        "filename": out_name,
        "width": target_w,
        "height": target_h,
        "url": f"/api/prepared/{out_name}",
        "offset_x": int(offset_x or 0),
        "offset_y": int(offset_y or 0),
    })


@app.get("/api/prepared/{filename}")
def get_prepared(filename: str):
    prep_path = OUTPUTS_DIR / "prepared" / filename
    if not prep_path.exists():
        return JSONResponse({"error": "not_found"}, status_code=404)
    return FileResponse(prep_path)


@app.post("/api/generate")
async def api_generate(
    lyrics: str = Form(...),
    dimension: Optional[str] = Form(None),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
    actor: Optional[str] = Form(None),
    concept: Optional[str] = Form(None),
    negative_prompt: Optional[str] = Form(None),
    seed: Optional[int] = Form(None),
    steps: Optional[int] = Form(None),
    cfg: Optional[float] = Form(None),
    sampler: Optional[str] = Form(None),
    workflow: Optional[str] = Form(None),
    reference_image: Optional[UploadFile] = File(None),
    prepared_ref: Optional[str] = Form(None),
    # store offsets used when preparing so UI can restore later
    prepared_offset_x: Optional[int] = Form(None),
    prepared_offset_y: Optional[int] = Form(None),
):
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    job = create_job(job_id)
    update_job(job_id, status=JobStatus.running.value, message="Starting...")

    run_dir = OUTPUTS_DIR / job_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Save original request (we will write to disk after determining ref file)
    request_data = {
        "lyrics": lyrics,
        "dimension": dimension,
        "width": width,
        "height": height,
        "actor": actor,
        "concept": concept,
        "negative_prompt": negative_prompt,
        "seed": seed,
        "steps": steps,
        "cfg": cfg,
        "sampler": sampler,
        # Persist selected workflow (may be overridden to Kontext if reference is used)
        "workflow": workflow,
        # Persist prepared reference info for history replay
        "prepared_ref": prepared_ref,
        "prepared_offset_x": prepared_offset_x,
        "prepared_offset_y": prepared_offset_y,
    }
    # Save reference image if provided
    ref_filename = None
    if reference_image is not None:
        ref_bytes = await reference_image.read()
        ref_filename = f"ref_{reference_image.filename}"
        (run_dir / ref_filename).write_bytes(ref_bytes)
    elif prepared_ref:
        # Copy prepared reference from prepared folder into this run folder
        prep_dir = OUTPUTS_DIR / "prepared"
        src = prep_dir / prepared_ref
        if src.exists():
            ref_filename = f"ref_{prepared_ref}"
            shutil.copy2(src, run_dir / ref_filename)

    # Now that we know the ref file name (if any), persist it into request.json
    if ref_filename:
        request_data["reference_filename"] = ref_filename
    (run_dir / "request.json").write_text(json.dumps(request_data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _bg_task():
        try:
            update_job(job_id, message="Generating prompts via LM Studio...", progress=0.05)
            # Derive a deterministic seed per job if none provided (ensures per-song consistency)
            effective_seed = seed if seed is not None else int(hashlib.md5(job_id.encode()).hexdigest()[:8], 16)
            prompts = []
            lm_raw = {}
            # Choose system prompt: prefer custom; else Kontext default if using reference image; else Base default
            selected_system_prompt = (
                SYSTEM_PROMPT_CUSTOM
                if SYSTEM_PROMPT_CUSTOM
                else (PROMPT_SYSTEM_KONTEXT if ref_filename else PROMPT_SYSTEM_BASE)
            )
            try:
                prompts, lm_raw = asyncio.run(
                    lyrics_to_prompts(lyrics, actor, concept, system_prompt=selected_system_prompt)
                )
            except Exception:
                prompts, lm_raw = asyncio.run(
                    lyrics_to_prompts(lyrics, actor, concept, system_prompt=selected_system_prompt)
                )

            if not prompts:
                raise RuntimeError("No prompts produced from lyrics")

            (run_dir / "prompts.json").write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")
            (run_dir / "lm_studio_raw.json").write_text(json.dumps(lm_raw, ensure_ascii=False, indent=2), encoding="utf-8")
            update_job(job_id, prompts=prompts, message="Prompts ready.", progress=0.2)

            # Prepare base canvas if no reference image
            W, H = (width or 0), (height or 0)
            if not W or not H:
                try:
                    dp = DimensionPreset(dimension) if dimension else DimensionPreset.default
                except Exception:
                    dp = DimensionPreset.default
                W, H = dim_to_size(dp)

            client = ComfyUIClient()

            # Create a blank canvas if no ref
            uploaded_name = None
            if ref_filename:
                # Upload provided reference
                try:
                    local_path = run_dir / ref_filename
                    uploaded_name = asyncio.run(client.upload_image(local_path))
                except Exception as e:
                    pass
            else:
                img = Image.new("RGB", (W, H), color=(255, 255, 255))
                blank_path = run_dir / f"blank_{W}x{H}.png"
                img.save(blank_path)
                try:
                    uploaded_name = asyncio.run(client.upload_image(blank_path))
                except Exception:
                    uploaded_name = None

            # Save ComfyUI upload info for reproducibility/debugging
            try:
                (run_dir / "comfyui_upload.json").write_text(
                    json.dumps({
                        "uploaded_name": uploaded_name,
                        "reference_filename": ref_filename,
                        "blank_canvas": (not bool(ref_filename)),
                        "width": W,
                        "height": H,
                    }, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

            # Select workflow based on reference image presence and user selection
            # Force Kontext if a reference image is used
            if ref_filename:
                workflow_path = WORKFLOW_PATH_KONTEXT
            else:
                sel = (request_data.get("workflow") or "").strip().lower()
                if sel.startswith("krea"):
                    workflow_path = WORKFLOW_PATH_KREA
                else:
                    workflow_path = WORKFLOW_PATH_BASE
            # Load workflow JSON with fallback if Krea path missing
            try:
                wf_text = Path(workflow_path).read_text(encoding="utf-8")
            except Exception:
                # Fallback to base if missing
                wf_text = Path(WORKFLOW_PATH_BASE).read_text(encoding="utf-8")
            wf = json.loads(wf_text)

            # Persist the base workflow and metadata used for this run
            try:
                (run_dir / "comfyui_workflow_base.json").write_text(wf_text, encoding="utf-8")
                (run_dir / "comfyui_workflow_meta.json").write_text(
                    json.dumps({"workflow_path": str(workflow_path)}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

            # Iterate prompts
            saved_images_all: list[str] = []
            for idx, p in enumerate(prompts, start=1):
                update_job(job_id, message=f"ComfyUI rendering {idx}/{len(prompts)}...", progress=0.2 + 0.7 * (idx / len(prompts)))
                # Apply prompt and image / size depending on workflow
                if ref_filename:
                    wfi = apply_text_and_image(wf, p, uploaded_name)
                else:
                    wfi = apply_text_size_base_flux(wf, p, negative_prompt, W, H)

                # Optional sampler/seed/steps/cfg injection if nodes exist
                sampler_node = wfi.get("31")
                if sampler_node and sampler_node.get("class_type") == "KSampler":
                    # Always apply per-job seed for consistency across this song
                    sampler_node.setdefault("inputs", {})["seed"] = int(effective_seed)
                    if steps is not None:
                        sampler_node.setdefault("inputs", {})["steps"] = int(steps)
                    if cfg is not None:
                        sampler_node.setdefault("inputs", {})["cfg"] = float(cfg)
                    if sampler:
                        sampler_node.setdefault("inputs", {})["sampler_name"] = str(sampler)

                # Queue prompt
                try:
                    # Save the fully constructed ComfyUI payload for this prompt index
                    try:
                        (run_dir / f"comfyui_payload_{idx:03d}.json").write_text(
                            json.dumps(wfi, ensure_ascii=False, indent=2), encoding="utf-8"
                        )
                    except Exception:
                        pass
                    prompt_id = asyncio.run(client.queue_prompt(wfi))
                    # Save ComfyUI queue response (prompt_id)
                    try:
                        (run_dir / f"comfyui_queue_{idx:03d}.json").write_text(
                            json.dumps({"prompt_id": prompt_id}, ensure_ascii=False, indent=2), encoding="utf-8"
                        )
                    except Exception:
                        pass
                    # Wait/poll history
                    # Simple polling loop
                    for _ in range(120):
                        history = asyncio.run(client.get_history(prompt_id))
                        # When images available, download
                        if history and prompt_id in history:
                            # Save the raw ComfyUI history for this prompt
                            try:
                                (run_dir / f"comfyui_history_{idx:03d}.json").write_text(
                                    json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
                                )
                            except Exception:
                                pass
                            images = asyncio.run(client.download_images(history, run_dir))
                            if images:
                                saved_images_all.extend([Path(x).name for x in images])
                                # Update job progressively so frontend can show images as they arrive
                                current_progress = 0.2 + 0.7 * (idx / len(prompts))
                                update_job(job_id, images=saved_images_all, message=f"ComfyUI rendering {idx}/{len(prompts)}...", progress=current_progress)
                                break
                        time.sleep(1.5)
                except Exception as e:
                    continue

            update_job(job_id, images=saved_images_all, status=JobStatus.completed.value, message="Done", progress=1.0)
            # Append history entry
            append_history({
                "job_id": job_id,
                "created_at": time.time(),
                "num_prompts": len(prompts),
                "images": saved_images_all,
                "request": request_data,
            })
        except Exception as e:
            update_job(job_id, status=JobStatus.failed.value, message=str(e))

    threading.Thread(target=_bg_task, daemon=True).start()

    return JSONResponse({"job_id": job_id})


# ---------- Helpers for render-from-prompts ----------
def _load_saved_request(job_id: str) -> dict:
    try:
        path = OUTPUTS_DIR / job_id / "request.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        return {}


def _load_saved_prompts(job_id: str) -> list[str]:
    try:
        path = OUTPUTS_DIR / job_id / "prompts.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except Exception:
        return []


@app.post("/api/render")
async def api_render(
    # Either provide prompts_json directly, or provide source_job_id to reuse prompts
    prompts_json: Optional[str] = Form(None),
    source_job_id: Optional[str] = Form(None),
    # Optional overrides (fallback to saved request if source_job_id is provided)
    dimension: Optional[str] = Form(None),
    width: Optional[int] = Form(None),
    height: Optional[int] = Form(None),
    negative_prompt: Optional[str] = Form(None),
    seed: Optional[int] = Form(None),
    steps: Optional[int] = Form(None),
    cfg: Optional[float] = Form(None),
    sampler: Optional[str] = Form(None),
    workflow: Optional[str] = Form(None),
):
    # Resolve prompts
    prompts: list[str] = []
    if prompts_json:
        try:
            parsed = json.loads(prompts_json)
            if isinstance(parsed, list):
                prompts = [str(x) for x in parsed]
        except Exception:
            return JSONResponse({"error": "invalid_prompts_json"}, status_code=400)
    elif source_job_id:
        prompts = _load_saved_prompts(source_job_id)
    if not prompts:
        return JSONResponse({"error": "no_prompts"}, status_code=400)

    # Create new job
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    create_job(job_id)
    update_job(job_id, status=JobStatus.running.value, message="Rendering from prompts...", progress=0.05)

    run_dir = OUTPUTS_DIR / job_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Base request (fallbacks from source job if provided)
    source_request = _load_saved_request(source_job_id) if source_job_id else {}
    request_data = {
        "lyrics": source_request.get("lyrics"),
        "dimension": dimension or source_request.get("dimension"),
        "width": width if width is not None else source_request.get("width"),
        "height": height if height is not None else source_request.get("height"),
        "actor": source_request.get("actor"),
        "concept": source_request.get("concept"),
        "negative_prompt": negative_prompt if negative_prompt is not None else source_request.get("negative_prompt"),
        "seed": seed if seed is not None else source_request.get("seed"),
        "steps": steps if steps is not None else source_request.get("steps"),
        "cfg": cfg if cfg is not None else source_request.get("cfg"),
        "sampler": sampler if sampler is not None else source_request.get("sampler"),
        "workflow": workflow if workflow is not None else source_request.get("workflow"),
        # carry over prepared/reference info if present in source request
        "prepared_ref": source_request.get("prepared_ref"),
        "prepared_offset_x": source_request.get("prepared_offset_x"),
        "prepared_offset_y": source_request.get("prepared_offset_y"),
        "reference_filename": source_request.get("reference_filename"),
    }
    (run_dir / "request.json").write_text(json.dumps(request_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "prompts.json").write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")

    # Determine canvas size
    W, H = (request_data.get("width") or 0, request_data.get("height") or 0)
    if not W or not H:
        try:
            dp = DimensionPreset(request_data.get("dimension")) if request_data.get("dimension") else DimensionPreset.default
        except Exception:
            dp = DimensionPreset.default
        W, H = dim_to_size(dp)

    def _bg_render():
        try:
            client = ComfyUIClient()
            # Create blank canvas and upload
            img = Image.new("RGB", (W, H), color=(255, 255, 255))
            blank_path = run_dir / f"blank_{W}x{H}.png"
            img.save(blank_path)
            try:
                uploaded_name = asyncio.run(client.upload_image(blank_path))
            except Exception:
                uploaded_name = None

            # Save ComfyUI upload info for render flow
            try:
                (run_dir / "comfyui_upload.json").write_text(
                    json.dumps({
                        "uploaded_name": uploaded_name,
                        "reference_filename": None,
                        "blank_canvas": True,
                        "width": W,
                        "height": H,
                    }, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

            # Select workflow for render (no reference path here); allow Krea toggle
            sel = ((request_data.get("workflow") or "").strip().lower())
            if sel.startswith("krea"):
                wf_path = WORKFLOW_PATH_KREA
            else:
                wf_path = WORKFLOW_PATH_BASE
            try:
                wf_text = Path(wf_path).read_text(encoding="utf-8")
            except Exception:
                wf_text = Path(WORKFLOW_PATH_BASE).read_text(encoding="utf-8")
            wf = json.loads(wf_text)

            # Persist the base workflow and metadata used for this render
            try:
                (run_dir / "comfyui_workflow_base.json").write_text(wf_text, encoding="utf-8")
                (run_dir / "comfyui_workflow_meta.json").write_text(
                    json.dumps({"workflow_path": str(wf_path)}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

            saved_images_all: list[str] = []
            total = max(1, len(prompts))
            for idx, p in enumerate(prompts, start=1):
                update_job(job_id, message=f"ComfyUI rendering {idx}/{total}...", progress=0.1 + 0.85 * (idx / total))
                wfi = apply_text_size_base_flux(wf, p, request_data.get("negative_prompt"), W, H)

                sampler_node = wfi.get("31")
                if sampler_node and sampler_node.get("class_type") == "KSampler":
                    if request_data.get("seed") is not None:
                        sampler_node.setdefault("inputs", {})["seed"] = int(request_data["seed"])
                    if request_data.get("steps") is not None:
                        sampler_node.setdefault("inputs", {})["steps"] = int(request_data["steps"])
                    if request_data.get("cfg") is not None:
                        sampler_node.setdefault("inputs", {})["cfg"] = float(request_data["cfg"])
                    if request_data.get("sampler"):
                        sampler_node.setdefault("inputs", {})["sampler_name"] = str(request_data["sampler"])

                try:
                    # Save the fully constructed ComfyUI payload for this prompt index
                    try:
                        (run_dir / f"comfyui_payload_{idx:03d}.json").write_text(
                            json.dumps(wfi, ensure_ascii=False, indent=2), encoding="utf-8"
                        )
                    except Exception:
                        pass
                    prompt_id = asyncio.run(client.queue_prompt(wfi))
                    # Save ComfyUI queue response (prompt_id)
                    try:
                        (run_dir / f"comfyui_queue_{idx:03d}.json").write_text(
                            json.dumps({"prompt_id": prompt_id}, ensure_ascii=False, indent=2), encoding="utf-8"
                        )
                    except Exception:
                        pass
                    for _ in range(120):
                        history = asyncio.run(client.get_history(prompt_id))
                        if history and prompt_id in history:
                            # Save the raw ComfyUI history for this prompt
                            try:
                                (run_dir / f"comfyui_history_{idx:03d}.json").write_text(
                                    json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
                                )
                            except Exception:
                                pass
                            images = asyncio.run(client.download_images(history, run_dir))
                            if images:
                                saved_images_all.extend([Path(x).name for x in images])
                                current_progress = 0.1 + 0.85 * (idx / total)
                                update_job(job_id, images=saved_images_all, message=f"ComfyUI rendering {idx}/{total}...", progress=current_progress)
                                break
                        time.sleep(1.5)
                except Exception:
                    continue

            update_job(job_id, images=saved_images_all, status=JobStatus.completed.value, message="Done", progress=1.0)
            append_history({
                "job_id": job_id,
                "created_at": time.time(),
                "num_prompts": len(prompts),
                "images": saved_images_all,
                "request": request_data,
                "source_job_id": source_job_id,
            })
        except Exception as e:
            update_job(job_id, status=JobStatus.failed.value, message=str(e))

    threading.Thread(target=_bg_render, daemon=True).start()
    return JSONResponse({"job_id": job_id})
