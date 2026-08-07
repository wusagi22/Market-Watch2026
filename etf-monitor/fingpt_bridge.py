# ============================================================
# fingpt_bridge.py — Market Watch ↔ FinGPT 輕量橋接
#
# 用途：把 RSS 標題交給 FinGPT 風格金融情緒／簡報層，
#       結果寫回 market-buzz.md。預設關閉，不影響現有 VADER 流程。
#
# 環境變數：
#   FINGPT_MODE=off|openai|openrouter|local   （預設 off）
#   OPENAI_API_KEY / FINGPT_API_KEY / OPENROUTER_API_KEY
#   FINGPT_BASE_URL                （可選；openrouter 預設 https://openrouter.ai/api/v1）
#   FINGPT_MODEL                   （openrouter 例：openai/gpt-4o-mini、google/gemini-2.0-flash）
#   FINGPT_REPO                    （local 模式：FinGPT 路徑）
#   FINGPT_SITE_URL / FINGPT_APP_NAME  （OpenRouter 建議標頭，可選）
# ============================================================

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def fingpt_mode() -> str:
    mode = (os.environ.get("FINGPT_MODE") or "off").strip().lower()
    # 有 OpenRouter key 且未顯式指定時，也可直接用 openrouter
    if mode in ("", "off") and os.environ.get("OPENROUTER_API_KEY"):
        return "off"
    return mode


def _resolve_api() -> tuple[str | None, str, str]:
    """回傳 (api_key, base_url, model)。"""
    mode = fingpt_mode()
    if mode == "openrouter":
        key = (
            os.environ.get("OPENROUTER_API_KEY")
            or os.environ.get("FINGPT_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        base = (
            os.environ.get("FINGPT_BASE_URL") or "https://openrouter.ai/api/v1"
        ).rstrip("/")
        model = os.environ.get("FINGPT_MODEL") or "openai/gpt-4o-mini"
        return key, base, model

    key = os.environ.get("FINGPT_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = (os.environ.get("FINGPT_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("FINGPT_MODEL") or "gpt-4o-mini"
    return key, base, model


def _label_from_score(score: float) -> str:
    if score > 0.05:
        return "😊 偏多"
    if score < -0.05:
        return "😟 偏空"
    return "😐 中性"


def _map_fingpt_label(raw: str) -> tuple[float, str]:
    text = (raw or "").strip().lower()
    if any(k in text for k in ("positive", "bullish", "偏多", "樂觀", "利多")):
        return 0.55, "😊 偏多"
    if any(k in text for k in ("negative", "bearish", "偏空", "悲觀", "利空")):
        return -0.55, "😟 偏空"
    return 0.0, "😐 中性"


def _openai_chat(messages: list[dict[str, str]], max_tokens: int = 400) -> str | None:
    api_key, base, model = _resolve_api()
    if not api_key:
        print(
            "⚠️ FinGPT bridge：未設定 API key "
            "（OPENROUTER_API_KEY / OPENAI_API_KEY / FINGPT_API_KEY）"
        )
        return None

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    # OpenRouter 建議附上（用於排名／限流識別，非強制）
    if "openrouter.ai" in base:
        headers["HTTP-Referer"] = os.environ.get(
            "FINGPT_SITE_URL", "https://new-market-watch2026.pages.dev/"
        )
        headers["X-Title"] = os.environ.get("FINGPT_APP_NAME", "Market-Watch2026")

    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError) as exc:
        print(f"⚠️ FinGPT API 呼叫失敗：{exc}")
        return None


def score_headline_openai(title: str) -> dict[str, Any]:
    """單則標題金融情緒（FinGPT instruction 風格）。"""
    engine = fingpt_mode() if fingpt_mode() in ("openai", "openrouter") else "openai"
    content = _openai_chat(
        [
            {
                "role": "system",
                "content": (
                    "You are FinGPT, a financial sentiment analyst. "
                    "Classify the news headline as positive, negative, or neutral "
                    "for risk assets / equity markets. Reply with ONE word only."
                ),
            },
            {"role": "user", "content": title},
        ],
        max_tokens=8,
    )
    if not content:
        return {"score": 0.0, "label": "😐 中性", "engine": engine, "raw": None}
    score, label = _map_fingpt_label(content)
    return {"score": score, "label": label, "engine": engine, "raw": content}


def enrich_headlines(
    headlines: list[dict[str, Any]],
    limit: int = 40,
) -> list[dict[str, Any]]:
    """
    為標題加上 fingpt_score / fingpt_label。
    mode=off → 原樣返回；失敗則保留 VADER score。
    """
    mode = fingpt_mode()
    if mode in ("", "off", "0", "false", "vader"):
        return headlines

    out: list[dict[str, Any]] = []
    for i, item in enumerate(headlines):
        row = dict(item)
        if i >= limit:
            out.append(row)
            continue
        try:
            if mode in ("openai", "openrouter"):
                result = score_headline_openai(str(item.get("title") or ""))
            elif mode == "local":
                result = _score_headline_local(str(item.get("title") or ""))
            else:
                print(f"⚠️ 未知 FINGPT_MODE={mode}，略過")
                return headlines
            row["fingpt_score"] = result["score"]
            row["fingpt_label"] = result["label"]
            row["fingpt_raw"] = result.get("raw")
            # 主題統計改用 FinGPT 分數（若有）
            row["score"] = float(result["score"])
        except Exception as exc:
            print(f"⚠️ FinGPT 標題失敗，保留 VADER：{exc}")
        out.append(row)
    return out


def _score_headline_local(title: str) -> dict[str, Any]:
    """
    Local FinGPT（需 GPU + transformers/peft）。
    未安裝時優雅降級。
    """
    repo = os.environ.get("FINGPT_REPO") or os.path.expanduser(
        "~/Documents/FinGPT"
    )
    if repo and repo not in os.sys.path:
        os.sys.path.insert(0, repo)

    try:
        # 延遲匯入，避免平常 pipeline 被重模型拖垮
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        from peft import PeftModel
    except ImportError as exc:
        raise RuntimeError(
            "local 模式需要 torch/transformers/peft；請先在 FinGPT 環境安裝"
        ) from exc

    base = os.environ.get("FINGPT_BASE_MODEL") or "meta-llama/Llama-2-7b-chat-hf"
    lora = (
        os.environ.get("FINGPT_LORA")
        or "FinGPT/fingpt-sentiment_llama2-13b_lora"
    )
    # 輕量提示：若無法載入大模型，呼叫端會 catch
    tokenizer = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        base,
        trust_remote_code=True,
        torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else None,
    )
    model = PeftModel.from_pretrained(model, lora)
    model.eval()

    prompt = (
        "Instruction: What is the sentiment of this news? "
        "Please choose an answer from {negative/neutral/positive}\n"
        f"Input: {title}\n"
        "Answer: "
    )
    inputs = tokenizer(prompt, return_tensors="pt")
    if torch.cuda.is_available():
        inputs = {k: v.cuda() for k, v in inputs.items()}
    with torch.no_grad():
        tokens = model.generate(**inputs, max_new_tokens=16)
    text = tokenizer.decode(tokens[0], skip_special_tokens=True)
    answer = text.split("Answer:")[-1].strip()
    score, label = _map_fingpt_label(answer)
    return {"score": score, "label": label, "engine": "local", "raw": answer}


def generate_daily_brief(
    topics: dict[str, Any],
    fear_greed: dict[str, Any],
    hot_tickers: list[tuple],
    headlines: list[dict[str, Any]],
) -> str | None:
    """
    用 FinGPT 風格產出「今日市場一句話 + 風險提示」Markdown 段落。
    僅 openai 模式實作（CI／無 GPU 可跑）；local 可之後擴充。
    """
    mode = fingpt_mode()
    if mode not in ("openai", "openrouter", "local"):
        return None

    topic_lines = []
    for name, data in list(topics.items())[:6]:
        topic_lines.append(
            f"- {name}: {data.get('sentiment')} · {data.get('count')}則 · "
            f"代表：{(data.get('top_titles') or ['—'])[0][:80]}"
        )
    tickers = ", ".join(t for t, _ in hot_tickers[:8]) or "—"
    fg = fear_greed or {}
    sample_titles = [h.get("title", "") for h in headlines[:12]]

    user_prompt = (
        "根據以下「每日市場討論表」素材，用繁體中文寫簡報（給 ETF 觀察者）：\n"
        "1) 今日市場主軸（3 點內）\n"
        "2) 風險／機會各 1–2 點\n"
        "3) 對 VOO／大盤投資人的一句行動建議（不要喊單）\n"
        "格式用 Markdown，語氣專業精簡。\n\n"
        f"Fear&Greed: {fg.get('value')} ({fg.get('label')})\n"
        f"熱門代號: {tickers}\n"
        f"主題統計:\n" + "\n".join(topic_lines) + "\n\n"
        "樣本標題:\n- " + "\n- ".join(sample_titles)
    )

    if mode in ("openai", "openrouter"):
        content = _openai_chat(
            [
                {
                    "role": "system",
                    "content": (
                        "You are FinGPT embedded in Market Watch 2026. "
                        "Write concise Traditional Chinese market briefs. "
                        "No investment advice disclaimer spam; one short note at end is enough."
                    ),
                },
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=700,
        )
        return content

    # local：暫以 openai 同等提示不可用時回傳 None
    print("⚠️ local 模式暫僅支援標題情緒；簡報請用 FINGPT_MODE=openai 或 openrouter")
    return None


def format_brief_section(brief: str | None, engine: str) -> list[str]:
    if not brief:
        return []
    return [
        "",
        "---",
        "",
        "## 🧠 FinGPT 市場解讀",
        "",
        f"> 引擎：`{engine}` · 與上方 VADER／關鍵字熱度互補，非投資建議",
        "",
        brief.strip(),
        "",
    ]
