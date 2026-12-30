"""Live-model brain eval harness: wahi parakh, asli model par.

Key lagte hi sach score mile, isliye taiyaar rakha hai. Bina key/model ke
ye imaandaari se ruk jata hai — fake score ko live score kabhi nahi bolta.

Chalana (server par, key sirf environment me, chat/commit me kabhi nahi):
    BRAIN_EVAL_PROVIDER=gemini AI_MODEL=<model> GEMINI_API_KEY=... \
        python -m shopping_ai.brain_live_eval --cases ai/evals/brain_v2_sealed.json
    BRAIN_EVAL_PROVIDER=ollama OLLAMA_MODEL=<model> \
        python -m shopping_ai.brain_live_eval --cases ai/evals/brain_v2_diagnostic.json

Report me har fail case ki id, ummeed aur mila hua jawab hota hai, taaki
galat samajh chhupe nahi. Emergency cases deterministic rules se jate hain
(model ka intezaar kabhi nahi) — source har case me likha hota hai, taaki
model score aur rules score alag dikhe.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from shopping_ai.brain import BrainInterpreter
from shopping_ai.brain_eval import EvalCase, _matches, load_cases


class LiveEvalNotConfigured(Exception):
    """Asli model laga hi nahi hai — score ka daava mana hai."""


def build_live_provider():
    """Environment se asli provider banao; na ho to saaf ruk jao."""
    kind = os.environ.get("BRAIN_EVAL_PROVIDER", "").strip().casefold()
    if kind == "gemini":
        if not os.environ.get("GEMINI_API_KEY"):
            raise LiveEvalNotConfigured(
                "GEMINI_API_KEY environment me nahi hai. Key server .env me "
                "secure entry se lagao, chat me kabhi mat bhejo."
            )
        model = os.environ.get("AI_MODEL", "").strip()
        if not model:
            raise LiveEvalNotConfigured("AI_MODEL environment me set karo.")
        from shopping_ai.config import AIConfig
        from shopping_ai.providers.gemini import GeminiProvider

        return GeminiProvider(
            AIConfig(provider="gemini", model=model, timeout_seconds=60)
        )
    if kind == "ollama":
        model = os.environ.get("OLLAMA_MODEL", "").strip()
        if not model:
            raise LiveEvalNotConfigured("OLLAMA_MODEL environment me set karo.")
        from shopping_ai.providers.chat import ChatProvider, ChatSettings

        return ChatProvider(
            ChatSettings(
                local_only=True,
                endpoint="http://127.0.0.1:11434/v1/chat/completions",
                model=model,
                response_mode="text",
                token_parameter="max_tokens",
            )
        )
    raise LiveEvalNotConfigured(
        "BRAIN_EVAL_PROVIDER=gemini ya ollama set karo. Bina asli model ke "
        "live score nahi banta — fake/rules score ko live mat samjho."
    )


async def run_live_eval(
    cases: tuple[EvalCase, ...],
    provider,
    *,
    concurrency: int = 1,
    pace_seconds: float = 4.5,
) -> dict:
    # Free tier 15 request/minute hai: default ek-ek karke, har case ke
    # beech pacing, taaki 429 se score jhootha na gire. Paid tier ho to
    # --concurrency/--pace-seconds se badha sakte ho.
    brain = BrainInterpreter(provider, max_attempts=2, timeout_seconds=60)
    semaphore = asyncio.Semaphore(max(1, min(concurrency, 8)))
    pace_lock = asyncio.Lock()
    last_call = 0.0

    async def one(case: EvalCase) -> dict:
        nonlocal last_call
        async with pace_lock:
            if pace_seconds > 0 and last_call:
                wait = pace_seconds - (asyncio.get_running_loop().time() - last_call)
                if wait > 0:
                    await asyncio.sleep(wait)
            last_call = asyncio.get_running_loop().time()
        async with semaphore:
            result = await brain.understand(
                case.message, active_flow=case.active_flow, history=case.history
            )
        return {
            "id": case.id,
            "category": case.category,
            "multi_turn": bool(case.history),
            "pass": _matches(result.intent, case.expect),
            "source": result.source,
            "fallback_used": result.fallback_used,
            "expected": f"{case.expect['skill']}/{case.expect['intent']}",
            "got": f"{result.intent.skill}/{result.intent.intent}",
            "confidence": result.intent.confidence,
            "clarification": bool(result.intent.clarification_question),
        }

    rows = await asyncio.gather(*(one(case) for case in cases))
    model_rows = [row for row in rows if row["source"] == "model"]
    multi = [row for row in rows if row["multi_turn"]]
    return {
        "scope": "ASLI model par chalaya gaya score. Source har case me hai; "
        "emergency/deterministic cases model score me nahi gine gaye.",
        "provider": getattr(provider, "name", type(provider).__name__),
        "total": len(rows),
        "passed": sum(row["pass"] for row in rows),
        "model_cases": len(model_rows),
        "model_passed": sum(row["pass"] for row in model_rows),
        "multi_turn_total": len(multi),
        "multi_turn_passed": sum(row["pass"] for row in multi),
        "fallback_cases": sum(row["fallback_used"] for row in rows),
        "failures": [row for row in rows if not row["pass"]],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--pace-seconds", type=float, default=4.5)
    args = parser.parse_args()
    try:
        provider = build_live_provider()
    except LiveEvalNotConfigured as error:
        print(f"LIVE EVAL NAHI CHALA: {error}", file=sys.stderr)
        raise SystemExit(2) from None
    import json

    report = asyncio.run(
        run_live_eval(
            load_cases(args.cases),
            provider,
            concurrency=args.concurrency,
            pace_seconds=args.pace_seconds,
        )
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
