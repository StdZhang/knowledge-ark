"""Optional smoke run against a real configured model.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\real_model_smoke.py

It reads `.env` through Settings.from_env(), refuses to run in extractive mode,
asks a small set of real questions through KnowledgeAgent, and writes the raw
responses to examples/sample-output/real-model/.  The regular unittest suite
never depends on a model server; this helper is for recording real-model runs.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from knowledge_ark.agent import KnowledgeAgent
from knowledge_ark.config import Settings
from knowledge_ark.knowledge import KnowledgeBase


OUT = ROOT / "examples" / "sample-output" / "real-model"
CASES = {
    "greeting": "你好！",
    "mood": "今天有点累",
    "general": "李白是谁？",
    "advice": "老板让我周末加班，我该怎么拒绝？",
    "rag": "员工入职满一年后，每年有几天年假？",
    "paraphrase": "在北京出差住酒店，一晚最多能报多少钱？",
    "refusal": "公司是否在火星设有研发中心？",
    "calculator": "请计算 (1280 * 0.85 + 60) / 2 等于多少？",
}


def main() -> int:
    settings = Settings.from_env()
    if not settings.is_generative:
        print("KA_LLM_PROVIDER is extractive; set a real model in .env first.")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    model_info: dict[str, object] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "label": settings.llm_label,
    }
    if settings.llm_provider == "openai_compatible":
        try:
            with urllib.request.urlopen(
                settings.llm_base_url.rstrip("/") + "/models", timeout=10
            ) as response:
                model_info["endpoint_models"] = json.load(response)
        except Exception as exc:  # model info is optional evidence
            model_info["endpoint_models_error"] = str(exc)
    (OUT / "model_info.json").write_text(
        json.dumps(model_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    kb = KnowledgeBase(settings)
    kb.ensure_ready()
    agent = KnowledgeAgent(settings, kb)
    for name, question in CASES.items():
        result = agent.answer(question, persist=False)
        (OUT / f"real_{name}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(
            f"{name:10s} {result['answer_mode']:20s} {result['route']:15s}"
            f" {result.get('timing_ms', {}).get('total', '?')} ms"
        )
        print("   ", result["answer"].replace("\n", " | ")[:240])
        if result.get("warnings"):
            print("    warnings:", result["warnings"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
