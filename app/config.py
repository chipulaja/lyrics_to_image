import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment from .env if present
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))

LM_STUDIO_BASE_URL = os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1")
LM_STUDIO_MODEL = os.getenv("LM_STUDIO_MODEL", "qwen/qwen3-4b-2507")

COMFYUI_BASE_URL = os.getenv("COMFYUI_BASE_URL", "http://127.0.0.1:8188")
COMFYUI_DEFAULT_INPUT_SUBFOLDER = os.getenv("COMFYUI_DEFAULT_INPUT_SUBFOLDER", "")

# Workflows
# Base (no reference image): flux dev checkpoint example
WORKFLOW_PATH_BASE = os.getenv(
    "WORKFLOW_PATH_BASE",
    str(BASE_DIR / "app" / "workflows" / "flux_dev_checkpoint_example.json"),
)
# Kontext (with reference): flux kontext
WORKFLOW_PATH_KONTEXT = os.getenv(
    "WORKFLOW_PATH_KONTEXT",
    str(BASE_DIR / "app" / "workflows" / "flux_kontext_dev_basic.json"),
)
# Krea (alternative base without reference)
WORKFLOW_PATH_KREA = os.getenv(
    "WORKFLOW_PATH_KREA",
    str(BASE_DIR / "app" / "workflows" / "flux_dev_krea.json"),
)
# Backward compatibility
WORKFLOW_PATH = os.getenv("WORKFLOW_PATH") or WORKFLOW_PATH_KONTEXT

OUTPUTS_DIR = Path(os.getenv("OUTPUTS_DIR", str(BASE_DIR / "outputs")))
LOGS_DIR = Path(os.getenv("LOGS_DIR", str(BASE_DIR / "logs")))

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)
