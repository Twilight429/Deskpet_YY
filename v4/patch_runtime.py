"""Small, documented patch for the pinned upstream release's inference imports."""
from pathlib import Path

target=Path(__file__).resolve().parent/"runtime"/"GPT-SoVITS"/"tools"/"my_utils.py"
source=target.read_text(encoding="utf-8")
if "# EchoCompanion: lazy web-only training helper imports." not in source:
    source=source.replace("import gradio as gr\n", "# EchoCompanion: lazy web-only training helper imports.\n")
    source=source.replace("import pandas as pd\n", "")
    source=source.replace("def check_for_existance(file_list: list = None, is_train=False, is_dataset_processing=False):\n", "def check_for_existance(file_list: list = None, is_train=False, is_dataset_processing=False):\n    import gradio as gr\n")
    source=source.replace("def check_details(path_list=None, is_train=False, is_dataset_processing=False):\n", "def check_details(path_list=None, is_train=False, is_dataset_processing=False):\n    import gradio as gr\n    import pandas as pd\n")
    target.write_text(source,encoding="utf-8")
print("Inference-only lazy imports ready.")
