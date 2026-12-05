import os
import json
import re
from typing import Dict, Any, Optional

# Path to configured project identity JSON file
CONFIG_PATH_1 = os.path.join(os.path.dirname(__file__), "config", "project_identity.json")
CONFIG_PATH_2 = os.path.join(os.path.dirname(os.path.dirname(__file__)), "configs", "project_identity.json")

# Default identity fallback if config file is missing
DEFAULT_IDENTITY = {
    "project": {
        "name": "Atlas",
        "type": "AI Research Intelligence Assistant",
        "description": "Atlas AI is an advanced AI research intelligence and orchestration assistant designed for scientific planning, deep research, reasoning, document analysis, and autonomous experimentation.",
        "purpose": "Research assistance, reasoning, information retrieval, document analysis, experimentation support, and AI-powered knowledge management.",
        "website": "https://toshit-portfolio.vercel.app/",
        "github": "https://github.com/ToshitSai/atlas",
        "creator": {
            "name": "Toshit Sai Galam",
            "role": "Founder / AI Product Developer",
            "education": "B.Tech in Artificial Intelligence & Machine Learning (AIML) at NxtWave Institute of Advanced Technologies (NIAT) | Chaitanya Deemed University, Hyderabad (2025 – 2029 Expected)",
            "focus": "Generative AI, Prompt Engineering, LLMs, AI Workflow Automation, and Full-Stack AI Product Development",
            "bio": "Toshit Sai Galam is an AI Product Developer and B.Tech CS (AI & ML) student in Hyderabad, India who builds and deploys LLM-powered web applications using the Claude API, OpenAI API, Gemini API, and Groq.",
            "projects": [
                "Atlas AI",
                "Idea Launch AI (Startup Idea Validator)",
                "HireScope AI (AI Resume & Portfolio Analyzer)",
                "CourseForge AI (AI Course Generator)",
                "Greetly (AI Personalized Message Generator)"
            ],
            "skills": "JavaScript, Python, HTML5, CSS3; React, Vite, Tailwind CSS, FastAPI, Flask, Supabase, MySQL; Claude API, OpenAI API, Gemini API, Groq",
            "certifications": "Anthropic (11 courses) and OpenAI Academy (3 courses)",
            "portfolio": "https://toshit-portfolio.vercel.app/",
            "website": "https://toshit-portfolio.vercel.app/",
            "github": "https://github.com/ToshitSai",
            "linkedin": "https://linkedin.com/in/toshit-sai-galam"
        }
    }
}


def load_project_identity() -> Dict[str, Any]:
    """Loads and returns the project identity from configuration files, or fallback if unreadable."""
    for path in [CONFIG_PATH_1, CONFIG_PATH_2]:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if "project" in data and "creator" in data["project"]:
                        return data
            except Exception as e:
                print(f"[PROJECT IDENTITY LOAD WARNING]: {e}")
    return DEFAULT_IDENTITY


def get_public_creator_profile() -> Dict[str, Any]:
    """Returns ONLY public, sanitized creator profile fields. Never exposes private data."""
    raw = load_project_identity().get("project", {}).get("creator", {})
    allowed_keys = {
        "name", "role", "education", "focus", "bio", "projects",
        "skills", "certifications", "portfolio", "website", "github", "linkedin"
    }
    return {k: raw[k] for k in allowed_keys if k in raw}


def get_public_project_info() -> Dict[str, Any]:
    """Returns ONLY public project identity fields."""
    raw = load_project_identity().get("project", {})
    return {
        "name": raw.get("name", "Atlas AI"),
        "type": raw.get("type", "AI Research Intelligence Assistant"),
        "description": raw.get("description", ""),
        "purpose": raw.get("purpose", "Research assistance, reasoning, information retrieval, document analysis, experimentation support, and AI-powered knowledge management."),
        "website": raw.get("website", ""),
        "github": raw.get("github", ""),
        "creator": get_public_creator_profile()
    }


# --------------------------------------------------------------------------- #
# Patterns & Semantic Matching
# --------------------------------------------------------------------------- #

# Explicit queries about ChatGPT / OpenAI (Must NOT route to Atlas creator)
CHATGPT_OPENAI_RE = re.compile(
    r"\b(who (created|built|made|founded|developed)\s+(chatgpt|openai|gpt|gpt-4|gpt-3\.5|gpt-4o|dall-e|sam altman))\b"
    r"|\b(what is (openai|chatgpt))\b"
    r"|\b(tell me about (openai|chatgpt))\b"
    r"|\b(who is (sam altman|greg brockman|ilya sutskever))\b",
    re.IGNORECASE
)

PROVIDER_NAME_RE = re.compile(
    r"\b(mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt|gpt(?:-\d+(?:\.\d+)?)?)\b",
    re.IGNORECASE,
)

PROVIDER_IDENTITY_LEAK_RE = re.compile(
    r"\b(?:i am|i'm|i am an|i'm an|my specific version was|this version was|this assistant was|this ai was)"
    r"\s+(?:created|built|developed|founded|made|trained|launched)\s+by\s+"
    r"(?:mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt|gpt)\b"
    r"|\b(?:mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt)\s+(?:created|built|developed|founded|made|trained|launched)\s+(?:me|you|this\s+(?:assistant|app|ai|project)|atlas|atlas ai|ai\s+scientist)\b",
    re.IGNORECASE,
)

# Conflation between creator and assistant ("Toshit the AI assistant")
CONFLATION_LEAK_RE = re.compile(
    r"\b(toshit\s+(?:also\s+known\s+as\s+toshit\s+)?(?:the\s+)?(?:ai\s+)?(?:research\s+)?(?:intelligence\s+)?assistant)\b"
    r"|\b(created\s+by\s+atlas)\b"
    r"|\b(atlas\s+created\s+(itself|myself))\b",
    re.IGNORECASE,
)

# Queries about underlying model powering Atlas vs application distinction
MODEL_POWER_RE = re.compile(
    r"\b(what (model|llm|engine|architecture)\s+(powers|drives|runs|is behind)\s+(you|atlas|atlas ai|ai scientist))\b"
    r"|\b(which\s+model\s+powers\s+(atlas|atlas ai|you))\b"
    r"|\b(what model powers you)\b"
    r"|\b(what model are you based on)\b"
    r"|\b(are you (powered by|using|run on)\s+(mistral|openai|gemini|anthropic|claude|gpt|qwen))\b"
    r"|\b(are you (chatgpt|gpt-4|openai|a gpt|an openai model))\b"
    r"|\b(what llm are you using)\b",
    re.IGNORECASE
)

APP_VS_MODEL_RE = re.compile(
    r"\b(is\s+atlas(\s+ai)?\s+(itself\s+)?(an?\s+)?(language\s+model|llm|model)\s+or\s+(an?\s+)?(ai\s+)?(application|system|platform|orchestrator|software|app))\b"
    r"|\b(are\s+you\s+(an?\s+)?(ai\s+)?(language\s+model|llm|model)\s+or\s+(an?\s+)?(ai\s+)?(application|software|app|system|platform))\b"
    r"|\b(difference\s+between\s+atlas\s+and\s+(its\s+)?(underlying\s+)?(models|llms))\b",
    re.IGNORECASE
)

# Creator / Founder / Builder of Atlas ("you" / "u")
CREATOR_RE = re.compile(
    r"\b(who('s|\s+(is|was|are|were))\s+(the\s+|your\s+|ur\s+|a\s+)?(founder|creator|author|builder|developer|maker|owner|designer)\s*(of\s+(the\s+)?(you|u|atlas|atlas ai|ai scientist|this project|this assistant|this app|this platform|this bot|this ai))?)\b"
    r"|\b(who\s+(created|built|made|founded|developed|designed|authored|started|established)\s+(the\s+)?(you|u|this assistant|this app|this platform|atlas|atlas ai|ai scientist|this project|this bot|this ai|this))\b"
    r"|\b(who('s|\s+is)\s+behind\s+(the\s+)?(you|u|this project|atlas|atlas\s+project|atlas\s+ai|ai scientist|this assistant|this platform|this app|this bot|this ai))\b"
    r"|\b(who\s+(owns|started|established)\s+(the\s+)?(you|u|atlas|atlas ai|ai scientist|this project|this assistant|this app|this bot))\b"
    r"|\b(who('s|\s+is)\s+the\s+(creator|founder|author|builder|developer|maker|owner|designer)\b)"
    r"|\b(what\s+is\s+(the\s+name\s+of\s+)?(your|ur)?\s*creator'?s\s+name)\b"
    r"|\b(who\s+is\s+toshit(\s+sai)?(\s+galam)?)\b",
    re.IGNORECASE
)

HALLUCINATED_IDENTITY_PATTERNS = [
    re.compile(r"\b(large language model,?\s+(developed|created|trained)\s+by\s+google)\b", re.IGNORECASE),
    re.compile(r"\b(developed\s+by\s+google)\b", re.IGNORECASE),
    re.compile(r"\b(created\s+by\s+google)\b", re.IGNORECASE),
    re.compile(r"\b(trained\s+by\s+google)\b", re.IGNORECASE),
    re.compile(r"\b(i am a large language model,?\s+developed by openai)\b", re.IGNORECASE),
    re.compile(r"\b(i am chatgpt)\b", re.IGNORECASE),
    re.compile(r"\b(i'm chatgpt)\b", re.IGNORECASE),
    re.compile(r"\b(i am mistral|i'm mistral|i am claude|i'm claude|i am gemini|i'm gemini)\b", re.IGNORECASE),
]


def _build_authoritative_project_identity_response() -> str:
    """Return the canonical Atlas AI project identity response."""
    info = get_public_project_info()
    display_name = info["name"] if re.search(r"\bAI\b", info["name"], re.I) else f"{info['name']} AI"
    creator = info["creator"]
    return (
        f"**{display_name}** was created and developed by **{creator['name']}**.\n\n"
        f"Toshit is a {creator['education']} student specializing in Artificial Intelligence and Machine Learning. "
        f"He developed {display_name} as an advanced {info['type']} with autonomous deep research, reasoning, "
        f"document analysis, and experimentation capabilities.\n\n"
        f"**Core Purpose:** {info['purpose']}"
    )


def _build_app_vs_model_explanation() -> str:
    """Return the authoritative distinction between Atlas AI application and underlying LLMs."""
    info = get_public_project_info()
    creator = info["creator"]
    return (
        f"**{info['name']} is an AI application, not a language model by itself.** It was created by **{creator['name']}**.\n\n"
        f"It coordinates model calls and research tools as an orchestration layer. "
        f"The application can route requests to language models configured for this deployment. "
        f"{configured_model_identity()} The active model may vary by task; I can't identify an unconfigured model."
    )


def _response_has_provider_identity_leak(response_text: str) -> bool:
    """Generic safety check: reject provider self-identification when the user is asking about Atlas."""
    if not response_text:
        return False
    text = response_text.strip()
    if not text:
        return False

    if PROVIDER_IDENTITY_LEAK_RE.search(text) or CONFLATION_LEAK_RE.search(text):
        return True

    if re.search(r"\b(?:i am|i'm)\s+(?:mistral\s+ai|openai|anthropic|gemini|google|deepmind|claude|chatgpt|gpt)\b", text, re.IGNORECASE):
        return True

    for pattern in HALLUCINATED_IDENTITY_PATTERNS:
        if pattern.search(text):
            return True

    provider_claims = re.findall(
        r"\b(?:mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt|gpt)\b",
        text,
        re.IGNORECASE,
    )
    if not provider_claims:
        return False

    if re.search(r"\b(?:created|built|developed|founded|made|trained|launched)\s+by\s+(?:mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt)\b", text, re.IGNORECASE):
        return True
    if re.search(r"\b(?:mistral\s+ai|openai|anthropic|google|deepmind|gemini|claude|chatgpt)\s+(?:created|built|developed|founded|made|trained|launched)\s+(?:me|you|atlas)\b", text, re.IGNORECASE):
        return True

    return False


def sanitize_llm_identity_hallucinations(response_text: str, user_message: str = "") -> str:
    """Reject provider identity leakage or creator-product conflation for identity queries."""
    if CHATGPT_OPENAI_RE.search(user_message):
        return response_text

    # Conflation cleanup: If response says Toshit is the assistant, fix it immediately
    if CONFLATION_LEAK_RE.search(response_text):
        return _build_authoritative_project_identity_response()

    if not is_identity_intent(user_message):
        return response_text

    if _response_has_provider_identity_leak(response_text):
        return _build_authoritative_project_identity_response()

    return response_text

# Follow-up questions about the creator (education, background, projects)
CREATOR_STUDY_RE = re.compile(
    r"\b(what\s+(does|did)\s+(he|she|they|your creator|toshit)\s+(study|studied|major in))\b"
    r"|\b(what\s+is\s+(his|her|their|your creator'?s)\s+(educational\s+)?(education|degree|qualification|background))\b"
    r"|\b(where\s+does\s+he\s+study)\b",
    re.IGNORECASE
)

CREATOR_BACKGROUND_RE = re.compile(
    r"\b(what\s+is\s+(his|her|their|your creator'?s)\s+(background|focus|specialization|experience))\b"
    r"|\b(what\s+is\s+(he|she|they|your creator|toshit)\s+working\s+on)\b"
    r"|\b(what\s+are\s+(his|her|their|your creator'?s)\s+focus\s+areas)\b",
    re.IGNORECASE
)

CREATOR_PROJECTS_RE = re.compile(
    r"\b(what\s+projects\s+has\s+(he|she|they|your creator|toshit)\s+(built|created|made|developed))\b"
    r"|\b(what\s+has\s+(he|she|they|your creator|toshit)\s+built)\b"
    r"|\b(where\s+can\s+i\s+see\s+(his|her|their|your creator'?s)\s+(work|github|projects))\b",
    re.IGNORECASE
)

PROJECT_INFO_RE = re.compile(
    r"\b(what\s+is\s+(the\s+)?(core\s+)?(purpose|mission|goal|objective)\s+of\s+(atlas|atlas\s+ai|ai\s+scientist))\b"
    r"|\b(what\s+is\s+(atlas|atlas\s+ai|ai\s+scientist))\b"
    r"|\b(tell\s+me\s+about\s+(atlas|atlas\s+ai|ai\s+scientist))\b"
    r"|\b(what\s+does\s+(atlas|atlas\s+ai|ai\s+scientist)\s+do)\b",
    re.IGNORECASE
)

SELF_RE = re.compile(r"^\s*(?:who|what)\s+(?:are|is)\s+(?:you|this assistant|this ai)\s*\??\s*$", re.I)


def identity_system_instruction() -> str:
    """Authoritative, config-derived instruction for any LLM answer path."""
    info = get_public_project_info()
    creator = info["creator"].get("name", "Toshit Sai Galam")
    return (
        f"You are Atlas AI, a dedicated AI Research Intelligence Assistant created by {creator}. "
        f"The application identity is authoritative: {creator} is the human founder/creator, and Atlas AI is the assistant. "
        "Never conflate the creator with the assistant (never say 'Toshit the assistant'). "
        f"When the user asks who created, founded, built, or developed Atlas, state clearly that it was created by {creator}. "
        "Atlas AI is an AI research application and multi-agent system, which coordinates tools, memory, and model routing. "
        "Do not substitute the identity of third-party model providers (OpenAI, Google, Anthropic, Mistral) as your creator. "
        "Never invent personal information about the creator beyond their public background."
    )


def configured_model_identity() -> str:
    """Return configured model or routing architecture."""
    providers = []
    if os.environ.get("LOCAL_LLM_BASE_URL"):
        providers.append(f"Local Gen-4 Qwen3-1.7B ({os.environ.get('LOCAL_LLM_MODEL', 'qwen3-17b-gen4-qlora')})")
    if os.environ.get("GEMINI_API_KEY"):
        providers.append("Google Gemini (Gemini 2.5 Flash Lite)")
    if os.environ.get("ANTHROPIC_API_KEY"):
        providers.append("Anthropic (Claude Sonnet 4.6)")
    if os.environ.get("OPENAI_API_KEY"):
        providers.append("OpenAI (GPT-4o-mini)")
    if os.environ.get("MISTRAL_API_KEY"):
        providers.append("Mistral (Mistral Small)")
    
    if providers:
        return "Hybrid Model Architecture using: " + ", ".join(providers)
    return "The exact configured underlying model information is unavailable in this runtime."


def classify_identity_query(message: str) -> Optional[str]:
    """Categorizes message into an identity sub-type."""
    msg = message.strip()

    # If the user is explicitly asking about ChatGPT / OpenAI, do NOT intercept as Atlas identity
    if CHATGPT_OPENAI_RE.search(msg):
        return None

    if APP_VS_MODEL_RE.search(msg):
        return "APP_VS_MODEL"

    if MODEL_POWER_RE.search(msg):
        return "MODEL_POWER"

    if SELF_RE.search(msg):
        return "SELF"

    if CREATOR_RE.search(msg):
        return "CREATOR"

    if CREATOR_STUDY_RE.search(msg):
        return "CREATOR_STUDY"

    if CREATOR_BACKGROUND_RE.search(msg):
        return "CREATOR_BACKGROUND"

    if CREATOR_PROJECTS_RE.search(msg):
        return "CREATOR_PROJECTS"

    if PROJECT_INFO_RE.search(msg):
        return "PROJECT_INFO"

    return None


def is_identity_intent(message: str) -> bool:
    """Returns True if the message is a project/creator identity query."""
    return classify_identity_query(message) is not None


def handle_identity_response(message: str, last_topic: Optional[str] = None) -> Dict[str, Any]:
    """Generates natural response for project/creator identity queries."""
    sub_type = classify_identity_query(message)
    info = get_public_project_info()
    creator = info["creator"]

    if sub_type == "CREATOR":
        portfolio_url = creator.get("portfolio") or creator.get("website") or "https://toshit-portfolio.vercel.app/"
        projects_list = ", ".join(creator.get("projects") or ["Atlas AI"])
        response_text = (
            f"**{info['name']}** was founded and built by **{creator['name']}**.\n\n"
            f"- **Portfolio:** [{portfolio_url}]({portfolio_url})\n"
            f"- **GitHub:** [{creator.get('github', 'https://github.com/ToshitSai')}]({creator.get('github', 'https://github.com/ToshitSai')})\n"
            f"- **LinkedIn:** [{creator.get('linkedin', 'https://linkedin.com/in/toshit-sai-galam')}]({creator.get('linkedin', 'https://linkedin.com/in/toshit-sai-galam')})\n\n"
            f"**Resume Summary**\n"
            f"- **Role:** {creator.get('role', 'AI Product Developer')}\n"
            f"- **Education:** {creator.get('education', 'B.Tech CS (AI & ML)')}\n"
            f"- **Projects:** {projects_list}\n"
            f"- **Technical Skills:** {creator.get('skills', 'JavaScript, Python, React, FastAPI, Claude API, OpenAI API, Gemini API, Groq')}\n"
            f"- **Certifications:** {creator.get('certifications', 'Anthropic (11 courses), OpenAI Academy (3 courses)')}"
        )

    elif sub_type == "APP_VS_MODEL":
        response_text = _build_app_vs_model_explanation()

    elif sub_type == "CREATOR_STUDY":
        response_text = (
            f"**{creator['name']}** is pursuing a **{creator['education']}** degree (Computer Science Engineering "
            f"specializing in Artificial Intelligence and Machine Learning)."
        )

    elif sub_type == "CREATOR_BACKGROUND":
        response_text = (
            f"**{creator['name']}**'s primary focus areas are **{creator['focus']}**.\n\n"
            f"{creator['bio']}"
        )

    elif sub_type == "CREATOR_PROJECTS":
        projects_list = ", ".join(creator.get("projects", [info['name']]))
        portfolio_url = creator.get("portfolio") or creator.get("website") or "https://toshit-portfolio.vercel.app/"
        github_link = f" · GitHub: {creator['github']}" if creator.get("github") else ""
        response_text = (
            f"**{creator['name']}** is the founder and lead developer of **{info['name']}**.\n\n"
            f"**Key Projects:** {projects_list}.\n\n"
            f"**Portfolio:** [{portfolio_url}]({portfolio_url}){github_link}"
        )

    elif sub_type == "PROJECT_INFO":
        response_text = (
            f"**{info['name']}** is a {info['type']} created by **{creator['name']}**.\n\n"
            f"**Purpose:** {info['purpose']}\n\n"
            f"Key Capabilities:\n"
            f"- **Autonomous Research Loop**: Multi-step hypothesis planning, experimental design, and literature synthesis.\n"
            f"- **Model Routing**: Requests can use models configured for this deployment; {configured_model_identity()}\n"
            f"- **Unified RAG with CRAG**: Multi-document ingestion, dense semantic search, and corrective grounding.\n"
            f"- **Persistent Research Memory**: Layer 3 multi-session memory tracking verified research hypotheses."
        )

    elif sub_type == "MODEL_POWER":
        model_desc = configured_model_identity()
        response_text = (
            f"**{info['name']}** is an AI application created by **{creator['name']}**. "
            f"It can route work through models configured for this deployment. {model_desc}"
        )

    elif sub_type == "SELF":
        response_text = (
            f"I am **{info['name']}**, an {info['type']} created by **{creator['name']}**.\n\n"
            f"My purpose is to provide {info['purpose'].lower()}"
        )

    else:
        if CHATGPT_OPENAI_RE.search(message):
            response_text = (
                f"No. I am **{info['name']}**, a separate AI research application created by **{creator['name']}**. "
                "The exact model configured for this deployment is not available to me right now."
            )
        else:
            response_text = _build_authoritative_project_identity_response()

    return {
        "intent": "PROJECT_IDENTITY",
        "subType": sub_type,
        "response": response_text
    }
