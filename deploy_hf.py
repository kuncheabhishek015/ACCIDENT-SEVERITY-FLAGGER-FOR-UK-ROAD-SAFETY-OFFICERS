"""
One-command deployment helper for Hugging Face Spaces (Docker SDK) + Firebase Hosting.

Usage:
    python -m pip install huggingface_hub
    python deploy_hf.py --repo-id <hf-username>/<space-name> --token <hf-write-token>

Or via environment variables:
    HF_TOKEN=<hf-write-token> python deploy_hf.py --repo-id <hf-username>/<space-name>
"""

import argparse
import os
import re
import subprocess
import sys

IGNORE_PATTERNS = [
    ".git",
    ".git/**",
    ".firebase",
    ".firebase/**",
    ".pytest_cache",
    ".pytest_cache/**",
    "**/__pycache__",
    "**/__pycache__/**",
    "*.pyc",
    ".venv",
    ".venv/**",
    "venv/**",
    "env/**",
    ".env",
    ".day_tracker",
    "post_day.ps1",
    "post_day.py",
    "*.docx",
    "*.pdf",
    "*.ipynb",
    "*.lnk",
    "reports/*.pptx",
    "reports/*.html",
]


def space_url_from_repo_id(repo_id: str) -> str:
    """Computes the canonical *.hf.space URL for a Hugging Face Space repo_id."""
    if "/" not in repo_id:
        raise ValueError(f"Expected '<username>/<space-name>', got '{repo_id}'.")
    owner, space = repo_id.split("/", 1)
    slug = re.sub(r"[^a-z0-9-]+", "-", f"{owner}-{space}".lower()).strip("-")
    return f"https://{slug}.hf.space"


def update_frontend_config(api_url: str, config_path: str = "frontend/js/config.js"):
    """Updates API_BASE_URL in frontend/js/config.js so Firebase Hosting points to the Space."""
    with open(config_path, "r", encoding="utf-8") as f:
        content = f.read()

    updated = re.sub(
        r"API_BASE_URL:\s*'[^']*'",
        f"API_BASE_URL: '{api_url.rstrip('/')}'",
        content,
        count=1,
    )
    if updated == content and api_url.rstrip("/") not in content:
        raise RuntimeError(f"Could not locate API_BASE_URL in {config_path}.")

    with open(config_path, "w", encoding="utf-8") as f:
        f.write(updated)


def main():
    parser = argparse.ArgumentParser(
        description="Deploy the Flask + ML Docker backend to a Hugging Face Space."
    )
    parser.add_argument(
        "--repo-id",
        required=True,
        help="Target Hugging Face Space ID, e.g. yourname/accident-severity-flagger",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("HF_TOKEN", ""),
        help="Hugging Face Write access token (or set HF_TOKEN env var).",
    )
    parser.add_argument(
        "--private",
        action="store_true",
        help="Create the Space as private (note: Firebase frontend needs a public Space).",
    )
    parser.add_argument(
        "--skip-firebase",
        action="store_true",
        help="Skip updating frontend/js/config.js and running firebase deploy.",
    )
    args = parser.parse_args()

    try:
        from huggingface_hub import HfApi
    except ImportError:
        print("Missing dependency 'huggingface_hub'. Install it with:")
        print("  python -m pip install huggingface_hub")
        sys.exit(1)

    token = args.token.strip() or None
    api = HfApi(token=token)

    print(f"Creating/verifying Docker Space '{args.repo_id}'...")
    api.create_repo(
        repo_id=args.repo_id,
        repo_type="space",
        space_sdk="docker",
        private=args.private,
        exist_ok=True,
    )

    root_dir = os.path.dirname(os.path.abspath(__file__))
    print("Uploading Docker backend, STATS19 CSV, and serialized ML models...")
    api.upload_folder(
        folder_path=root_dir,
        repo_id=args.repo_id,
        repo_type="space",
        ignore_patterns=IGNORE_PATTERNS,
        commit_message="Deploy Dockerized STATS19 Flask ML backend",
    )

    hf_url = space_url_from_repo_id(args.repo_id)
    print(f"Hugging Face Space uploaded: https://huggingface.co/spaces/{args.repo_id}")
    print(f"Expected Backend API URL:    {hf_url}")

    if not args.skip_firebase:
        cfg_path = os.path.join(root_dir, "frontend", "js", "config.js")
        update_frontend_config(hf_url, cfg_path)
        print(f"Updated {cfg_path} -> {hf_url}")
        print("Deploying updated frontend to Firebase Hosting...")
        subprocess.run(["firebase", "deploy", "--only", "hosting"], cwd=root_dir, check=True)


if __name__ == "__main__":
    main()
