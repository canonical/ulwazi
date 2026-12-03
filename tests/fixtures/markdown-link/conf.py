import sys
from pathlib import Path

# Makes the fake sphinx-llm extensions next to this file importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))

project = "Markdown link"
extensions = ["ulwazi"]
html_theme = "ulwazi"
html_context = {
    "github_url": "https://github.com/example/markdown-link",
    "feedback": True,
}
