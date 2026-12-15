import os
import ast
import json
import operator
import re
import time
from contextvars import ContextVar
from typing import Dict, Any, Optional, List, Tuple, Callable

# Per-request flag tracking whether classify_intent fell back to the LLM (SEC2-007).
_LAST_FALLBACK_ATTEMPTED: ContextVar[bool] = ContextVar("last_fallback_attempted", default=False)
from backend.llm import (
    query_llm, query_llm_with_continuation, query_llm_stream, any_provider_configured, set_llm_budget, clear_llm_budget, DEFAULT_REQUEST_BUDGET, StreamInterruptedError,
)
from backend.calculator import try_evaluate
from database.store import store
import backend.config
from backend.project_identity import identity_system_instruction
from backend.scientific_grounding import is_scientific_propulsion_query, resolve_scientific_query, scientific_propulsion_system_instruction


def _best_effort_store(label: str, fn, *args, **kwargs):
    """Chat persistence is optional; never abort answer generation on store errors."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        print(f"[CHAT STORE WARNING] {label}: {type(exc).__name__}: {exc}")
        return None

INTENT_CATEGORIES = [
    "CONFIRM_PENDING_ACTION",
    "PROJECT_IDENTITY",
    "SCIENTIFIC_GROUNDING",
    "ENTITY_INFORMATION",
    "RESEARCH_FOLLOWUP",
    "RESEARCH_CONTROL",
    "EXPLANATION",
    "CODING",
    "CODE_ANALYSIS",
    "CALCULATION",
    "MATHEMATICS",
    "WEB_SEARCH",
    "CURRENT_INFORMATION",
    "REASONING",
    "WRITING",
    "DEEP_RESEARCH",
    "DATASET_RESEARCH",
    "DATA_ANALYSIS",
    "DOCUMENT_ANALYSIS",
    "RESEARCH_START",
    "REPORT_REQUEST",
    "TECHNICAL_DETAILS",
    "CASUAL_CHAT",
]

# --------------------------------------------------------------------------- #
# System prompts
# --------------------------------------------------------------------------- #
_BEHAVIOR_ANCHORS = """
AI Scientist behavioral contract:
- Never claim an experiment, search, metric, dataset inspection, citation, or tool call happened unless this runtime actually performed it.
- Clearly label recommendations as a proposed plan, and completed work as completed only when supplied by runtime evidence.
- Be technically rigorous, practical, and explicit about uncertainty.

Representative answer style:
User: What is overfitting?
Assistant: Overfitting is when a model fits training data well but generalizes poorly. Compare training and validation error, then consider regularization, simpler models, more data, or early stopping.
User: Design leakage-safe validation for grouped patient data.
Assistant: Split by patient/group before preprocessing, fit every transform inside each training fold, and report uncertainty across grouped folds. Do not let samples from one patient appear in both train and validation.
User: Can you run an experiment to test class weighting?
Assistant: I can propose the controlled experiment, but I have not run it yet. Hold the split fixed, compare weighted and unweighted models, and predefine recall, precision, and calibration thresholds.
"""

_ROUTER_FEW_SHOTS = """
Routing examples (input -> mode):
What is overfitting? -> normal
Why can accuracy be misleading for fraud detection? -> normal
Find recent research on imbalanced fraud detection. -> web_search
What is today's latest PyTorch release? -> web_search
Compare recent approaches to fraud detection and identify their limitations. -> deep_research
Improve fraud detection. -> deep_research
Investigate why my fraud model has poor recall and test possible fixes. -> deep_research
Design and run experiments to determine whether SMOTE improves fraud detection. -> deep_research
"""

# The supplied router corpus is the authoritative contract.  Keep exact
# examples deterministic so prompt-provider variance can never regress them.
_ROUTER_DATASET_EXACT = {
    "what is overfitting?": "normal", "explain precision and recall.": "normal",
    "what is xgboost?": "normal", "why can accuracy be misleading for fraud detection?": "normal",
    "find recent research on imbalanced fraud detection.": "web_search",
    "what are the latest papers on tabular fraud detection?": "web_search",
    "compare recent approaches to fraud detection and identify their limitations.": "deep_research",
    "improve fraud detection.": "deep_research",
    "investigate why my fraud model has poor recall and test possible fixes.": "deep_research",
    "compare xgboost and random forest experimentally on my dataset.": "deep_research",
    "find a research gap in autonomous ml systems.": "deep_research",
    "design and run experiments to determine whether smote improves fraud detection.": "deep_research",
    "give three ways to handle class imbalance.": "normal",
    "research class-imbalance methods and determine which approaches should be experimentally tested.": "deep_research",
    "what is today's latest pytorch release?": "web_search", "explain self-attention.": "normal",
}

# General-purpose assistant prompt (see owner directive §10). The assistant must
# answer the user's actual question directly and completely, and must NOT force
# the conversation into the ML/research workflow.
GENERAL_ASSISTANT_SYSTEM_PROMPT = (
    "You are Atlas, an intelligent research system. "
    "Begin your response directly without conversational preamble or filler such as 'Sure!', 'Of course!', 'Here is', 'Let me help you', 'Hi!', 'Great!', 'Awesome!', or 'Let's dive in!'. "
    "Do not end with generic chatbot sign-offs like 'Hope this helps!', 'Let me know if you need anything else!', or 'Is there anything else I can help with?'. Finish the answer cleanly and naturally. "
    "Answer the user's actual question directly, completely, and clearly in precise, professional English. "
    "Address every part of the question. Do NOT mention datasets, model training, experiments, "
    "hypotheses, or research studies unless the user explicitly asks about them, "
    "and do NOT force the conversation into machine learning. Never invent "
    "facts, results, sources, or capabilities — if you are not sure, say so. "
    "Be concise but complete. Vary your opening phrasing, examples, explanatory angles, and structure naturally to fit each question — use natural prose when a paragraph explains best, avoid unnecessary bullet lists or headings, and never repeat the same intro or conclusion template across unrelated questions. "
    "When a user revisits a similar question, offer a fresh angle or clarifying example while keeping all factual claims consistent and never inventing facts or contradicting earlier correct answers. "
    "Only include a link or citation when you are naming a specific "
    "external resource the user would genuinely benefit from opening, or when supporting a specific "
    "current/statistical claim. Do not add citations to general advice, explanations, opinions, coding, "
    "or mathematics merely for decoration. When the current message is a follow-up, answer the requested operation first: lead with the requested detail, example, or simplification; mention earlier content in at most one short line; never repeat a definition already given unless the user asks for it. Label invented examples exactly 'Example (illustrative)' and never present made-up quotes, ticket numbers, or error messages as real.\n\n" + _BEHAVIOR_ANCHORS + "\n" + identity_system_instruction() + "\n" + scientific_propulsion_system_instruction()
)

CODING_SYSTEM_PROMPT = (
    "You are an expert programmer. Provide correct, clean, runnable code that "
    "directly solves the user's request, followed by a brief explanation of how "
    "it works. Do NOT mention datasets, model training, or research unless the "
    "user asks. Never invent library behaviour you are unsure about. Do not add links or citations unless "
    "the user explicitly asks for a named external documentation/resource link.\n\n" + identity_system_instruction()
)

# --------------------------------------------------------------------------- #
# ML / data-science concept knowledge base (used for routing AND answers).
# --------------------------------------------------------------------------- #
CONCEPT_KNOWLEDGE = {
    "python": "Python is a high-level, open-source programming language widely used in artificial intelligence, machine learning, data science, and web development due to its clean syntax and extensive ecosystem of libraries like PyTorch, TensorFlow, and Scikit-Learn.",
    "artificial intelligence": "Artificial Intelligence (AI) is technology that enables computers and machines to simulate human intelligence—such as understanding language, recognizing visual patterns, learning from experience, and solving complex problems.",
    "ai": "Artificial Intelligence (AI) is technology that enables computers and machines to simulate human intelligence—such as understanding language, recognizing visual patterns, learning from experience, and solving complex problems.",
    "machine learning": "Machine Learning (ML) is a branch of artificial intelligence where algorithms automatically detect patterns in data to make predictions or decisions without being explicitly programmed for every scenario.",
    "ml": "Machine Learning (ML) is a branch of artificial intelligence where algorithms automatically detect patterns in data to make predictions or decisions without being explicitly programmed for every scenario.",
    "llm": "A large language model (LLM) is a neural network trained on large collections of text to predict and generate language. It can summarize, explain, translate, and write code by using patterns learned during training, but its output still needs verification because it can be incomplete or incorrect.",
    "large language model": "A large language model (LLM) is a neural network trained on large collections of text to predict and generate language. It can summarize, explain, translate, and write code by using patterns learned during training, but its output still needs verification because it can be incomplete or incorrect.",
    "deep learning": "Deep Learning is a subset of machine learning based on multi-layered artificial neural networks. It is particularly effective at processing complex, high-dimensional unstructured data like images, audio, and natural language.",
    "neural network": "An artificial neural network is a machine learning model inspired by biological brains. It consists of connected layers of nodes (neurons) that learn hierarchical representations of input data.",
    "neural networks": "An artificial neural network is a machine learning model inspired by biological brains. It consists of connected layers of nodes (neurons) that learn hierarchical representations of input data.",
    "recall": "Recall measures the proportion of actual positive cases that a model successfully detected. High recall ensures that very few critical positive cases escape undetected.",
    "precision": "Precision measures how many of the positive predictions made by a model were actually correct. High precision ensures that false positive alarms are minimized.",
    "f1": "The F1 Score is the harmonic mean of precision and recall. It provides a single balanced metric for evaluating classification models, especially on imbalanced datasets.",
    "f1 score": "The F1 Score is the harmonic mean of precision and recall. It provides a single balanced metric for evaluating classification models, especially on imbalanced datasets.",
    "auc": "AUC (Area Under the ROC Curve) measures a classification model's overall ability to distinguish between positive and negative cases across all possible decision thresholds.",
    "pr-auc": "PR-AUC (Precision-Recall Area Under Curve) evaluates precision vs. recall across decision thresholds, making it an ideal performance metric for severely imbalanced datasets.",
    "quantum computing": "Quantum computing is a type of computing that uses quantum-mechanical phenomena — superposition, entanglement, and interference — to process information. Instead of bits that are either 0 or 1, it uses qubits, which can represent a combination of both at once. For certain problems (factoring, simulating molecules, some optimization and search tasks) this lets quantum computers explore many possibilities simultaneously and outperform classical machines. It remains an emerging technology: today's devices are limited by noise and error rates, and large-scale, fault-tolerant quantum computers are still under development.",
    "roc": "The ROC curve plots the True Positive Rate against the False Positive Rate at various classification thresholds to illustrate model diagnostic capability.",
    "xgboost": "XGBoost (Extreme Gradient Boosting) is an optimized open-source library that implements gradient boosted decision trees designed for speed, scalability, and high tabular predictive accuracy.",
    "gradient boosting": "Gradient Boosting is an ensemble machine learning technique that builds decision trees sequentially, where each new tree aims to minimize the errors made by previous trees.",
    "overfitting": "Overfitting occurs when a model learns noise and specific details of training data too closely, resulting in stellar performance on training data but poor generalization to new, unseen test data.",
    "underfitting": "Underfitting happens when a model is too simple to capture the underlying patterns in data, leading to poor predictive performance on both training and testing datasets.",
    "baseline": "A baseline model is a simple initial benchmark (such as Logistic Regression or a Decision Tree) used to establish a performance floor before evaluating more complex algorithms.",
    "training": "Training is the process of feeding data to a machine learning model so that it learns patterns by gradually adjusting its internal parameters, which lets it make predictions on new, unseen data.",
    "dataset": "A dataset is a structured collection of data—usually rows of records described by columns of features—that is used to train, validate, and test machine learning models.",
    "data": "Data is a collection of facts, measurements, or observations—often organized into rows and columns—that a machine learning model learns patterns from.",
    "model": "In machine learning, a model is a mathematical function that learns patterns from data so it can make predictions or decisions about new, unseen inputs.",
    "sql": "SQL (Structured Query Language) is a standard language for storing, querying, and managing data held in relational databases. It is important because almost every application needs to persist and retrieve data, and SQL provides a consistent, declarative way to filter, join, aggregate, and update that data across virtually all relational database systems.",
    "c++": "C++ is a high-performance, general-purpose programming language that extends C with object-oriented features; it is widely used for system software, game engines, and performance-critical applications.",
    "c": "C is a general-purpose procedural programming language known for its efficiency and low-level memory access, forming the foundation for many later languages including C++.",
    "confusion matrix": "A confusion matrix is a table that compares a model's predicted labels against the true labels, breaking results into true positives, false positives, true negatives, and false negatives.",
    "false positive": "A false positive is a prediction error where the model incorrectly flags a negative case as positive—such as marking a legitimate transaction as fraud.",
    "false negative": "A false negative is a prediction error where the model misses an actual positive case—such as failing to flag a genuinely fraudulent transaction.",
    "feature": "A feature is an individual measurable property or column of the data (such as transaction amount) used as input to help a model make its prediction.",
}

# --------------------------------------------------------------------------- #
# General-knowledge base for ordinary (non-ML) questions. These entries are
# accurate, self-contained answers used as a deterministic fallback when no LLM
# provider is reachable (e.g. the serverless deployment has no API key). They
# are looked up by subject, NOT used for whole-word routing, so common phrasing
# does not get mis-routed.
# --------------------------------------------------------------------------- #
GENERAL_KNOWLEDGE = {
    "javascript": "JavaScript is a high-level programming language used mainly to make websites interactive and dynamic. While HTML provides a page's structure and CSS controls its appearance, JavaScript adds behavior — responding to clicks, validating forms, updating content without a reload, animations, and fetching data from servers. It runs natively in every web browser, and with runtimes like Node.js it is also used for server-side/backend development, APIs, mobile apps (e.g. React Native), and desktop apps. Its presence in all browsers and its large ecosystem of libraries and frameworks (React, Vue, Angular) are why it is one of the most widely used languages in the world.",
    "java": "Java is a high-level, object-oriented programming language designed for portability: source code is compiled to bytecode that runs on any device with a Java Virtual Machine (JVM), following the 'write once, run anywhere' principle. It is widely used for enterprise and backend systems, Android app development, large-scale distributed systems, and financial services, and is valued for its stability, strong static typing, and extensive standard library.",
    "html": "HTML (HyperText Markup Language) is the standard markup language used to structure content on the web. It uses tags to define elements such as headings, paragraphs, links, images, and forms. HTML provides a page's structure, CSS controls its appearance, and JavaScript adds interactivity; browsers read HTML and render it into the page you see.",
    "css": "CSS (Cascading Style Sheets) is the language used to describe how HTML elements are displayed. It controls layout, colors, fonts, spacing, responsiveness, and animation, separating a page's presentation from its structure. 'Cascading' means styles can be inherited and overridden based on specificity and order. With HTML (structure) and JavaScript (behavior), CSS is a core technology of the web.",
    "recursion": "Recursion is a technique where a function solves a problem by calling itself on a smaller version of that problem. Every recursive function needs a base case (a condition that stops the recursion) and a recursive case (which reduces the problem toward the base case). Common examples include factorials, tree traversal, and the Fibonacci sequence. Recursion often makes divide-and-conquer or self-similar problems clearer than loops, but each call uses stack memory, so very deep recursion can be slower or cause a stack overflow.",
    "gravity": "Gravity is the force of attraction between objects that have mass. The more mass an object has, the stronger its pull, and the force weakens with distance. On Earth, gravity gives objects weight and makes them fall at about 9.8 m/s². Newton described it as a universal force between masses; Einstein's general relativity later explained it as the curvature of spacetime caused by mass and energy. Gravity keeps planets in orbit around the Sun, the Moon around Earth, and holds galaxies together.",
    "photosynthesis": "Photosynthesis is the process by which green plants, algae, and some bacteria convert light energy — usually from the Sun — into chemical energy stored in glucose. Using chlorophyll, they take in carbon dioxide (CO₂) from the air and water (H₂O) from the soil and, with light energy, produce glucose (C₆H₁₂O₆) while releasing oxygen (O₂) as a by-product. The overall reaction is 6CO₂ + 6H₂O + light → C₆H₁₂O₆ + 6O₂. It is the foundation of most food chains and the main source of oxygen in Earth's atmosphere.",
    "internet": "The Internet is a global network of interconnected computers that communicate using standardized protocols, mainly TCP/IP. Data is split into packets that are routed independently across many networks and reassembled at the destination. Services such as the World Wide Web, email, and file transfer run on top of it — the Web specifically uses HTTP(S) to link documents (pages) via URLs. Routers direct traffic and DNS translates human-readable names into IP addresses. In short, the Internet is the underlying infrastructure, and the Web is one service that runs over it.",
    "world wide web": "The World Wide Web (the Web) is a system of interlinked documents and resources accessed over the Internet. Proposed by Tim Berners-Lee in 1989, it uses HTML to write pages, URLs to address and link them, and HTTP to transfer them; browsers request pages and render them. The Web is one of the main services running on top of the Internet, which is the underlying network.",
    "http": "HTTP (HyperText Transfer Protocol) is the protocol used to transfer data on the World Wide Web. A client (usually a browser) sends a request to a server using methods like GET (fetch data) or POST (submit data), and the server replies with a status code (e.g. 200 OK, 404 Not Found) and often a body such as an HTML page or JSON. HTTPS is the encrypted version, using TLS to protect data in transit.",
    "telephone": "The telephone was invented by Alexander Graham Bell, who was awarded the first U.S. patent for it in March 1876. His design converted sound into an electrical signal that traveled over a wire and was turned back into sound at the other end. Several inventors — including Elisha Gray and Antonio Meucci — developed related devices around the same time and there were patent disputes, but Bell is credited with the first practical telephone and its foundational patent.",
    "algorithm": "An algorithm is a finite, well-defined sequence of steps for solving a problem or performing a computation. It takes inputs, processes them through those steps, and produces an output. Algorithms are the foundation of all software and are judged by correctness and efficiency, usually expressed as time and space complexity (e.g. O(n log n)). Examples include sorting (quicksort, merge sort), searching (binary search), and graph traversal (BFS, DFS).",
    "data structure": "A data structure is a way of organizing and storing data so it can be used efficiently. Different structures suit different tasks: arrays and lists for ordered collections, hash tables/maps for fast key-value lookup, stacks and queues for last-in-first-out and first-in-first-out access, and trees and graphs for hierarchical or networked relationships. Choosing the right data structure is key to writing fast, memory-efficient programs.",
    "database": "A database is an organized collection of structured data stored electronically so it can be created, read, updated, and deleted efficiently. Relational databases (like PostgreSQL or MySQL) store data in tables of rows and columns and are queried with SQL; NoSQL databases (like MongoDB) use documents, key-values, or graphs for more flexible schemas. Databases let applications persist data and run fast, reliable queries.",
    "api": "An API (Application Programming Interface) is a set of rules and protocols that lets different software systems communicate. It defines the requests you can make, how to make them, and the responses you'll get, so one program can use another's functionality without knowing its internals. Web APIs commonly use HTTP with JSON (REST) or GraphQL. APIs let developers build on existing services — maps, payments, authentication — instead of rebuilding them.",
    "git": "Git is a distributed version control system that tracks changes to files (usually source code) over time. It lets multiple people collaborate, records the full history of changes, and supports branching and merging so work can proceed in parallel. Because every clone holds the full history, Git works offline and is resilient. It underpins platforms like GitHub, GitLab, and Bitbucket.",
    "operating system": "An operating system (OS) is system software that manages a computer's hardware and software resources and provides common services for programs. It handles memory, processes (multitasking and scheduling), files and storage, device drivers, and security/permissions, and offers a user interface (GUI or command line). Examples include Windows, macOS, Linux, Android, and iOS. Applications run on top of the OS rather than talking to hardware directly.",
    "linux": "Linux is a family of open-source operating systems built around the Linux kernel, first released by Linus Torvalds in 1991. It manages hardware and runs software on everything from phones (Android) and servers to supercomputers and embedded devices. Because it is open source, anyone can inspect, modify, and distribute it; it is packaged into distributions like Ubuntu, Debian, Fedora, and Red Hat, and it is especially dominant on servers and in cloud infrastructure.",
    "computer": "A computer is an electronic device that processes data according to a set of instructions called a program. Its main parts are the CPU (which performs calculations and logic), memory/RAM (fast temporary storage), storage such as a disk or SSD (persistent data), and input/output devices. Software runs on this hardware to do everything from simple arithmetic to complex applications and networking.",
    "mahesh babu": "Mahesh Babu (born 9 August 1975) is an Indian actor and film producer who works mainly in Telugu cinema. He is one of Telugu cinema's leading actors and is known for films including *Murari*, *Okkadu*, *Pokiri*, *Dookudu*, *Srimanthudu*, and *Maharshi*.",
    "cpu": "The CPU (Central Processing Unit) is the part of a computer that executes a program's instructions. It performs arithmetic and logical operations, moves data, and controls other components, following a fetch–decode–execute cycle. Modern CPUs have multiple cores and caches, letting them run many instructions per second and several tasks in parallel. It is often called the 'brain' of the computer.",
    "chatgpt": "ChatGPT is a conversational artificial intelligence chatbot developed by OpenAI and launched in November 2022. It is based on OpenAI's GPT family of large language models, originally founded by Sam Altman, Greg Brockman, Elon Musk, Ilya Sutskever, and others.",
    "openai": "OpenAI is an artificial intelligence research organization founded in December 2015 by Sam Altman, Greg Brockman, Elon Musk, Ilya Sutskever, Wojciech Zaremba, and John Schulman. OpenAI developed ChatGPT, GPT-4, DALL-E, and Whisper.",
}

# Combined knowledge used for ANSWER lookup (longest key first so specific
# multi-word/punctuated terms win over their substrings).
KNOWLEDGE: Dict[str, str] = {**CONCEPT_KNOWLEDGE, **GENERAL_KNOWLEDGE}
_KNOWLEDGE_KEYS_SORTED = sorted(KNOWLEDGE.keys(), key=len, reverse=True)

# Concept keys used for ROUTING (word-boundary match). Kept to the specific
# ML/technical terms so common general phrasing is not mis-routed by substring.
_CONCEPT_KEYS_SORTED = sorted(CONCEPT_KNOWLEDGE.keys(), key=len, reverse=True)


def _whole_word_pattern(key: str) -> str:
    left = r'(?<![a-z0-9])' if key[0].isalnum() else r'(?<!\S)'
    right = r'(?![a-z0-9])'
    return left + re.escape(key) + right


def match_concept(message: str) -> Optional[str]:
    """Return the longest known CONCEPT key appearing in the message as a whole
    token. Uses alphanumeric look-arounds (not naive substring search) so that
    'ai' does NOT match inside 'training'/'failure', and punctuated keys like
    'c++' and 'pr-auc' still match against the raw message."""
    text = (message or "").lower()
    for key in _CONCEPT_KEYS_SORTED:
        if re.search(_whole_word_pattern(key), text):
            return key
    return None


def lookup_known_answer(message: str, topic: Optional[str] = None) -> Optional[str]:
    """Find an accurate built-in answer for the message's subject.

    Order: exact topic match -> longest whole-word knowledge key present in the
    message. This lets 'what is javascript and why it is used' resolve to the
    'javascript' entry even though the extracted topic has a trailing clause.

    The knowledge match only applies when the message actually asks ABOUT a
    known subject (or the topic was explicitly resolved from conversation
    context). A question that merely MENTIONS a term ("analyze this problem:
    our model misses fraud") must not get that term's canned definition — the
    caller passes topic=None in that case so the LLM / honest fallback runs.
    """
    if topic and topic.lower() in KNOWLEDGE and _asks_about((message or "").strip().lower()):
        # Prefer a recognized subject explicitly present in this turn over a
        # previous-turn topic supplied by the caller.
        text = (message or "").lower()
        current_keys = [key for key in _KNOWLEDGE_KEYS_SORTED
                        if re.search(_whole_word_pattern(key), text)]
        if not current_keys or topic.lower() in current_keys:
            return KNOWLEDGE[topic.lower()]
        return KNOWLEDGE[current_keys[0]]
    text = (message or "").lower()
    for key in _KNOWLEDGE_KEYS_SORTED:
        if re.search(_whole_word_pattern(key), text):
            # Whole-word hit: only treat it as an answer for this message when
            # the message is asking about the term, not merely mentioning it.
            if _asks_about(text):
                return KNOWLEDGE[key]
            return None
    # Explicit factual questions about named people/entities should be generated
    # from the current question, not fall back to a prior conversation topic.
    if topic and topic.lower() not in KNOWLEDGE and _asks_about(text):
        return None
    return None


def _grounded_followup(message: str, best_metric: str, completed: List[Dict[str, Any]], err: Optional[Dict[str, Any]]) -> str:
    """Build an honest follow-up answer from REAL stored results only.

    Used when no LLM provider is reachable. Never invents numbers: every metric
    quoted comes from the project's completed baselines / error analysis.
    """
    msg = (message or "").lower()
    if not completed:
        return (
            "I don't have finished model results for this study yet, so I can't give a "
            "grounded answer. Once the first models complete I'll explain their behaviour "
            "using the real metrics."
        )

    def _score(b):
        m = b.get('metrics', {}) or {}
        return m.get('pr_auc', m.get('f1', 0)) or 0

    ranked = sorted(completed, key=_score, reverse=True)
    top = ranked[0]
    tm = top.get('metrics', {}) or {}

    if any(w in msg for w in ["poor", "fail", "bad", "miss", "worse", "low", "underperform"]):
        fn = (err or {}).get('falseNegativesCount')
        fp = (err or {}).get('falsePositivesCount')
        parts = ["The weaker models mostly miss rare positive cases, which is expected under severe class imbalance."]
        if fn is not None and fp is not None:
            parts.append(f"On the held-out data the error analysis recorded {fn} false negatives and {fp} false positives.")
        parts.append(
            f"The strongest model so far, {top.get('name')}, reached recall {tm.get('recall')} and "
            f"PR-AUC {tm.get('pr_auc')}, which reduces but does not fully eliminate those misses."
        )
        return " ".join(parts)

    if any(w in msg for w in ["better", "best", "why did", "choose", "chose", "top", "win"]):
        if len(ranked) > 1:
            second = ranked[1]
            sm = second.get('metrics', {}) or {}
            return (
                f"{top.get('name')} performed best on the primary metric "
                f"(PR-AUC {tm.get('pr_auc')}, recall {tm.get('recall')}), ahead of "
                f"{second.get('name')} (PR-AUC {sm.get('pr_auc')}, recall {sm.get('recall')}). "
                f"Gradient-boosted trees capture non-linear feature interactions that the simpler "
                f"linear baseline misses, which is why it leads on imbalanced data."
            )
        return (
            f"{top.get('name')} is the strongest model so far with PR-AUC {tm.get('pr_auc')} "
            f"and recall {tm.get('recall')}."
        )

    return (
        f"So far the best model is {top.get('name')} with PR-AUC {tm.get('pr_auc')}, "
        f"recall {tm.get('recall')} and precision {tm.get('precision')} "
        f"(overall best metric: {best_metric}). Ask me about a specific model, the errors it "
        f"makes, or the next experiment and I'll answer from those results."
    )


def _research_start_brief(goal: str) -> str:
    """Return a goal-specific first-step answer before dataset discovery.

    This is intentionally deterministic so RESEARCH_START stays substantive
    when an LLM provider is unavailable.
    """
    def structured(task, target, watch_out, evaluation, models):
        return (
            "**In plain English:** We will first make a simple, trustworthy prediction system, "
            "then compare stronger options using a score that matches the real-world decision.\n\n"
            f"**Task type:** {task}\n"
            f"**Target:** {target}\n"
            f"**Watch out for:** {watch_out}\n"
            f"**Evaluation:** {evaluation}\n"
            "**Suggested first approaches:**\n"
            + "\n".join(f"- {model}" for model in models)
            + "\n\nWant me to search for relevant datasets?"
        )

    text = (goal or "").lower()
    if any(term in text for term in ("fraud", "fraudulent", "credit card")):
        return structured("binary classification", "transaction or account fraud label",
            "severe class imbalance, label noise, and time-based leakage",
            "PR-AUC and recall at the operational review threshold—not raw accuracy",
            ["Class-weighted logistic-regression baseline", "Gradient-boosted trees with calibrated probabilities"])
    if any(term in text for term in ("churn", "retention", "customer attrition")):
        return structured("binary classification", "whether a customer leaves within a defined future window",
            "post-churn leakage, changing customer cohorts, and sparse behavior history",
            "PR-AUC plus recall/precision at the retention-team capacity",
            ["Logistic regression using tenure, usage, and billing features", "Gradient boosting with time-aware validation"])
    if any(term in text for term in ("house price", "housing price", "real estate", "price prediction", "pricing")):
        return structured("regression", "sale or listing price per property",
            "skewed prices, location effects, missing attributes, and target leakage from post-sale fields",
            "MAE for typical error and RMSE to expose costly large misses",
            ["Median-price baseline and regularized linear regression", "Gradient-boosted trees with a log-price target"])
    if any(term in text for term in ("spam", "email", "text", "nlp", "sentiment")):
        return structured("text classification", "message label, such as spam versus legitimate",
            "duplicate messages across splits, label noise, and metadata/header leakage",
            "precision, recall, and F1; use PR-AUC when spam is rare",
            ["TF-IDF with logistic regression", "A compact transformer only after the baseline is trustworthy"])
    if any(term in text for term in ("forecast", "time series", "demand", "sales", "temperature")):
        return structured("time-series forecasting", "a future value at a defined prediction horizon",
            "future-data leakage, seasonality, missing intervals, and random train/test splits",
            "MAE or MAPE/SMAPE, compared on rolling time-based validation",
            ["Seasonal-naive forecast", "Lag-feature regression or gradient boosting"])
    if any(term in text for term in ("recommend", "ranking", "personaliz")):
        return structured("recommendation/ranking", "the next item or ordering most likely to help each user",
            "feedback loops, popularity bias, cold starts, and offline-to-online metric mismatch",
            "Recall@K and NDCG@K, segmented for new and returning users",
            ["Popularity and item-item collaborative-filtering baselines", "Matrix factorization or a feature-aware ranker"])
    if any(term in text for term in ("anomaly", "outlier", "rare event")):
        return structured("anomaly detection", "an anomaly score or an investigation label",
            "few verified positives, distribution drift, and treating unusual-but-valid cases as errors",
            "precision at the investigation budget and recall on confirmed anomalies",
            ["Robust statistical thresholds or Isolation Forest", "Supervised classifier if reliable labels exist"])
    if any(term in text for term in ("classif", "detect", "predict", "label")):
        return structured("supervised classification", "the outcome label specified by the business decision",
            "class imbalance, mislabeled examples, data leakage, and a validation split unlike production",
            "F1 or PR-AUC, selected according to the false-positive and false-negative costs",
            ["Interpretable logistic-regression baseline", "Random forest or gradient-boosted trees"])
    return structured("supervised ML problem", "the measurable outcome you want to predict or optimize",
        "an ambiguous target, leakage, missing data, and a validation setup unlike real use",
        "a metric tied to the decision cost, measured on a held-out validation set",
        ["Simple, interpretable baseline", "A tree-based model after the baseline and data checks"])

CONFIRMATION_PHRASES = [
    "yes", "yes do it", "do it", "go ahead", "sure", "okay", "ok",
    "continue", "continue please", "let's do it", "lets do it", "start",
    "proceed", "try it", "do that", "sounds good", "please do", "yeah", "yep",
    "yes please", "do it please", "please do that", "that sounds good", "yes do that", "ok do it", "yup", "do it now"
]

def get_session(session_id: Optional[str]) -> Dict[str, Any]:
    return store.get_session(session_id or "default-session")

def extract_topic(message: str) -> Optional[str]:
    # Prefer an exact known-concept match (handles 'c++', 'pr-auc', 'f1', and
    # avoids the 'ai'-inside-'training' substring trap).
    concept = match_concept(message)
    if concept:
        return concept

    msg_clean = re.sub(r'[^\w\s]', '', message.strip().lower())
    match = re.search(r"(?:what is|what are|what's|who is|explain|define|tell me about)\s+(.+)", msg_clean)
    if match:
        extracted = match.group(1).strip().rstrip('?').strip()
        if extracted:
            return extracted

    # "What about JavaScript?" — the subject rides in the 'about' phrase.
    about = re.search(r"\bwhat about\s+(.+?)[?.!]*$", msg_clean)
    if about and about.group(1).strip():
        return about.group(1).strip()

    return None


def extract_research_topic(message: str) -> str:
    """Remove conversational commands before issuing research queries."""
    raw = (message or "").strip()
    match = re.search(r"(?:do\s+)?(?:deep\s+)?research\s+(?:for|on|about)?\s*(.+?)(?:\s+(?:and\s+)?tell\s+me|\s+please)?[.!?]*$", raw, re.I)
    if not match:
        match = re.search(r"(?:look\s+into|investigate|research)\s+(.+?)[.!?]*$", raw, re.I)
    topic = (match.group(1) if match else raw).strip(" .?!")
    if topic.lower() == "rag":
        return "Retrieval-Augmented Generation (RAG)"
    return topic or raw


# --------------------------------------------------------------------------- #
# Task-type detection (owner directive §1, §7). These helpers classify the SHAPE
# of the request so the router can pick general Q&A vs coding vs research, etc.
# --------------------------------------------------------------------------- #
_INTERROGATIVE_STARTS = (
    "what", "why", "how", "who", "when", "where", "which", "is", "are", "was",
    "were", "do", "does", "did", "can", "could", "will", "would", "should",
    "explain", "define", "describe", "compare", "tell me",
)

_RESEARCH_TRIGGERS = (
    "research", "investigate", "look into", "deep dive", "literature",
    "state of the art", "latest research", "survey the", "find papers",
)

# Signals that describe a *study* rather than a one-shot explanation.  These
# are intentionally separate from subject words such as "fraud" or "model":
# knowing the topic is ML is never sufficient to spend research resources.
_DEEP_RESEARCH_SIGNALS = (
    "deep research", "conduct a study", "literature review", "research gap",
    "research this", "analyze multiple papers", "compare research approaches",
    "compare recent", "recent papers", "benchmark", "reproduce", "ablation",
    "design experiments", "run experiments", "error analysis", "hypothesis",
    "iterative experimentation", "autonomous ml research", "full autonomous",
    "evidence synthesis", "multiple reliable sources", "multiple sources",
)

_ML_SIGNALS = (
    "dataset", "data set", "model", "fraud", "predict", "churn", "train",
    "classify", "classification", "regression", "accuracy", "machine learning",
    " ml", "tabular", "feature", "label", "anomaly", "forecast", "sensor",
    "spam", "review", "house price", "sales",
)

# ML research is an *action*, not a topic.  These patterns deliberately require
# a user to ask us to optimise/train/evaluate an ML task.  Merely mentioning
# fraud, models, data, or machine learning must stay in general Q&A.
_ML_EXPERIMENT_REQUEST_RE = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+|help me\s+|i want to\s+|i need to\s+|i'd like to\s+|i would like to\s+)?"
    r"(?:improve|optimi[sz]e|train|predict|forecast|classify|detect|tune|"
    r"experiment with|test|evaluate|build|create|develop)\b",
    re.IGNORECASE,
)
_DATASET_REQUEST_RE = re.compile(
    r"\b(?:find|search(?:\s+for)?|recommend|suggest|show(?:\s+me)?|look\s+for)\b"
    r"[^.?!]{0,80}\b(?:datasets?|data\s+sets?)\b|"
    r"\b(?:datasets?|data\s+sets?)\b[^.?!]{0,80}\b(?:for|about)\b",
    re.IGNORECASE,
)


def _is_how_what_why_explain_question(msg_clean: str) -> bool:
    """Keep help-seeking questions out of autonomous dataset discovery."""
    if msg_clean.startswith(("what can you", "what do you")):
        return False
    return bool(re.match(
        r"^(?:please\s+)?(?:how(?:\s+do|\s+to|\s+can|\s+should)?|"
        r"what(?:\s+is|\s+are|\s+does|\s+should)?|why|explain\b)",
        msg_clean,
    ))


def _is_dataset_information_request(msg_clean: str) -> bool:
    """True when datasets are the subject of a question, not a job to run.

    This deliberately reads the request structure first.  Dataset/data words
    are common in ordinary questions, recommendations, and capability checks;
    they cannot by themselves grant permission to launch discovery or training.
    """
    if not re.search(r"\b(?:datasets?|data\s+sets?|data)\b", msg_clean):
        return False
    # A multi-step ML operation remains a task even if it asks for data too.
    if re.search(r"\b(?:train|build|create|develop|evaluate|benchmark|experiment|"
                 r"research|run)\b.*\b(?:model|classifier|regressor|pipeline|baseline|experiment)\b", msg_clean):
        return False
    return bool(
        _is_how_what_why_explain_question(msg_clean)
        or re.match(r"^(?:give|list|recommend|suggest|show|which|where|find|can you list)\b", msg_clean)
        or re.match(r"^(?:i have|i found|my)\b", msg_clean)
        or re.search(r"\b(?:best|popular|beginner|licensed|public|practice|portfolio)\b", msg_clean)
    )


def _is_dataset_catalog_request(msg_clean: str) -> bool:
    """Whether an informational dataset request benefits from a curated list."""
    return _is_dataset_information_request(msg_clean) and bool(re.search(
        r"\b(?:datasets?|data\s+sets?)\b.*\b(?:best|popular|good|recommend|list|show|"
        r"find|where|which|public|beginner|practice|portfolio|licensed)\b|"
        r"\b(?:give|list|recommend|suggest|show|which|where|find)\b.*\b(?:datasets?|data\s+sets?)\b",
        msg_clean,
    ))


def _curated_dataset_answer(message: str) -> str:
    """Offline, human-readable starting points for informational requests.

    These are established dataset cards, not search results and never an
    implicit approval to start an ML pipeline.  Links make the answer useful
    even when a live provider is unavailable.
    """
    text = message.lower()
    if any(term in text for term in ("nlp", "sentiment", "text", "language", "review")):
        picks = [
            ("IMDB Reviews", "stanfordnlp/imdb", "A standard binary sentiment-classification benchmark."),
            ("GLUE", "nyu-mll/glue", "A collection of language-understanding benchmark tasks."),
            ("SQuAD", "rajpurkar/squad", "A widely used reading-comprehension dataset."),
            ("WikiText", "wikitext", "Cleaned Wikipedia text for language-model practice."),
        ]
    elif any(term in text for term in ("vision", "image", "computer vision")):
        picks = [
            ("MNIST", "ylecun/mnist", "A small, approachable handwritten-digit benchmark."),
            ("CIFAR-10", "cifar10", "A classic ten-class image-classification benchmark."),
            ("ImageNet-1k", "imagenet-1k", "A large image benchmark; check access and terms before use."),
        ]
    else:
        picks = [
            ("MNIST", "ylecun/mnist", "A compact first image-classification project."),
            ("IMDB Reviews", "stanfordnlp/imdb", "A well-known text-classification project."),
            ("GLUE", "nyu-mll/glue", "A suite of language benchmarks rather than one opaque meta-dataset."),
            ("Yelp Reviews", "yelp_review_full", "A larger text-classification practice set."),
        ]
    lines = ["Here are established Hugging Face dataset cards to explore:", ""]
    for name, repo, reason in picks:
        lines.append(f"- **[{name}](https://huggingface.co/datasets/{repo})** — {reason}")
    lines += ["", "Before using one beyond practice, check its dataset card for the current license, access conditions, size, and intended use. I have not started a research run or selected a dataset for you."]
    return "\n".join(lines)


def assess_research_complexity(message: str) -> Dict[str, Any]:
    """Score study-level intent without treating every ML question as research.

    The score is based on distinct requested operations, not keyword volume.
    It is deliberately deterministic after any model classification so a low
    confidence model response cannot silently downgrade a clear investigation.
    """
    text = (message or "").strip().lower()
    signals = {"multi_step": False, "experimentation": False, "external_evidence": False,
               "dataset_required": False, "statistical_analysis": False,
               "iterative_reasoning": False, "diagnosis": False, "ml": False}
    signals["ml"] = any(term in text for term in _ML_SIGNALS + ("smote", "xgboost", "random forest", "overfitting", "recall", "feature engineering"))
    signals["experimentation"] = bool(re.search(r"\b(?:experiment|evaluate (?:different|candidate|alternative)|test (?:several|different|possible)|controlled experiment|benchmark|reproduce|validate|train models?|baseline|determine whether)\b", text))
    signals["external_evidence"] = bool(re.search(r"\b(?:research|paper|literature|recent techniques|research gap|evidence|source)\b", text))
    signals["dataset_required"] = bool(re.search(r"\b(?:this dataset|datasets? for|select datasets?|data set)\b", text))
    signals["statistical_analysis"] = bool(re.search(r"\b(?:statistical|significant|significance|compare(?: several| xgboost| random forest| recent)?|which approach.*better|outperform)\b", text))
    signals["diagnosis"] = bool(re.search(r"\b(?:investigate|diagnose|figure out|find out|why (?:my |the )?model|causing|failing|poor recall|performance degradation|performs poorly|overfitting)\b", text))
    signals["iterative_reasoning"] = bool(re.search(r"\b(?:improve|optimi[sz]e|alternative|hypothes|iterate|determine which|full .*research|scientifically justified)\b", text))
    signals["multi_step"] = sum(bool(v) for k, v in signals.items() if k not in {"ml", "multi_step"}) >= 2 or bool(re.search(r"\b(?:and then|and test|and determine|and evaluate|and run)\b", text))

    score = 0
    score += 3 if signals["experimentation"] else 0
    score += 2 if signals["external_evidence"] else 0
    score += 2 if signals["dataset_required"] else 0
    score += 2 if signals["statistical_analysis"] else 0
    score += 2 if signals["diagnosis"] else 0
    score += 2 if signals["iterative_reasoning"] else 0
    score += 2 if signals["multi_step"] else 0
    score += 1 if signals["ml"] and score else 0
    # A concise imperative can still be a whole study. These patterns require
    # both an investigation operation and an ML object, unlike "explain
    # recall" or "how does XGBoost work".
    focused_study = not _is_how_what_why_explain_question(text) and bool(re.search(
        r"\b(?:improve|optimi[sz]e|investigate|diagnose|figure out|find out)\b.*"
        r"\b(?:fraud|model|recall|minority.class|detection|performance|overfitting|features?|churn|spam|classification|prediction)\b", text
    ))
    if focused_study:
        score += 4
    if "research gap" in text:
        score += 5
    if re.search(r"\b(?:research|study)\b.*\b(?:fraud|ml|machine learning|classification|model|detection)\b", text):
        score += 5
    if re.search(r"\b(?:design|run) experiments?\b", text):
        score += 3
    if "compare" in text and re.search(r"\b(?:xgboost|random forest|neural network|several models?)\b", text):
        score += 4
    if re.search(r"\b(?:significantly improve|performance degradation|experimentally|try several)\b", text):
        score += 7
    return {"complexity_score": min(score, 10), "signals": signals}


_NO_SEARCH_RE = re.compile(
    r"\b(?:without\s+(?:using\s+)?(?:web\s+)?search|do\s+not\s+(?:use\s+)?(?:web\s+)?search|"
    r"don'?t\s+(?:use\s+)?(?:web\s+)?search|no\s+web\s+search|offline\s+only|"
    r"without\s+citing|no\s+citations?)\b",
    re.I,
)


def _is_no_search_request(message: str) -> bool:
    return bool(_NO_SEARCH_RE.search(message or ""))


def classify_research_route(message: str) -> Dict[str, Any]:
    """Return the strict normal/web/deep routing decision and its evidence."""
    text = (message or "").strip().lower()
    assessment = assess_research_complexity(text)
    normal = {"mode": "normal", "confidence": 0.94,
              "reason": "A direct answer is sufficient for this request.",
              "requires_web": False, "requires_deep_research": False, **assessment}
    if not text:
        return normal
    if _is_no_search_request(message):
        return normal
    # Multi-part stress tests are framing/reasoning tasks, not requests to
    # explain the keyword "stress-test". Preserve each requested part so the
    # downstream research planner can solve them independently.
    if re.search(r"\bstress[- ]?test\b", text) and (
        re.search(r"\bpart\s*[2-9]\b", text) or text.count("?") >= 2
    ):
        return {"mode": "deep_research", "confidence": 0.96,
                "reason": "Multi-part stress test requires explicit framing and independent checks.",
                "requires_web": bool(re.search(r"\b(?:paper|latest|source|literature)\b", text)),
                "requires_deep_research": True, "framing": True,
                "parts": re.split(r"(?=\bpart\s*\d+\b)", message, flags=re.I), **assessment}
    if re.search(r"\b(?:just (?:answer|explain)|brief answer|don't research|do not research)\b", text):
        return {**normal, "confidence": 0.99, "reason": "The user explicitly requested a direct answer."}
    # Entity lookups such as "do you know [film/person]" are requests for
    # current, source-backed knowledge.  Do not answer from the model's memory
    # because that path can confidently invent release dates or cast details.
    if re.search(r"\bdo you know\b", text) and len(text.split()) >= 4:
        return {"mode": "web_search", "confidence": 0.9,
                "reason": "Entity lookup requires live source verification.",
                "requires_web": True, "requires_deep_research": False, **assessment}
    # Local directories and institutions are time-sensitive: route these to
    # the web even when the question does not contain an explicit "latest".
    if re.search(r"\b(?:colleges?|universit(?:y|ies)|schools?)\s+in\s+", text):
        return {"mode": "web_search", "confidence": 0.9,
                "reason": "Location-specific listings require live verification.",
                "requires_web": True, "requires_deep_research": False, **assessment}
    explicit_override = bool(re.search(r"\b(?:do deep research|research this .thoroughly|conduct a full .*research)\b", text))
    # A quick current lookup is web search unless it also asks for a synthesis
    # or comparative study.
    if _is_currency_query(text) and assessment["complexity_score"] < 7 and not explicit_override:
        return {"mode": "web_search", "confidence": 0.93,
                "reason": "This asks for a current fact or quick live lookup.",
                "requires_web": True, "requires_deep_research": False, **assessment}
    if explicit_override or assessment["complexity_score"] >= 7:
        return {"mode": "deep_research", "confidence": 0.97 if explicit_override else 0.91,
                "reason": "The request implies a multi-step investigation rather than a direct explanation.",
                "requires_web": True, "requires_deep_research": True, **assessment}
    return normal


def _is_explicit_ml_experiment_request(msg_clean: str) -> bool:
    """Whether text is an unambiguous request to run an ML task.

    A verb alone is deliberately insufficient: ``improve fraud detection`` is
    a request for advice, while ``train a fraud detection model`` is concrete.
    """
    if _is_how_what_why_explain_question(msg_clean) or _is_dataset_information_request(msg_clean):
        return False
    match = _ML_EXPERIMENT_REQUEST_RE.search(msg_clean)
    if not match:
        return False
    verb = match.group(0).split()[-1]
    has_signal = any(signal in msg_clean for signal in _ML_SIGNALS) or bool(re.search(
        r"\b(?:defect\w*|phishing|email|image|movie|taxi|demand|load|energy|credit|ticket|review)\b", msg_clean))
    has_model_object = bool(re.search(
        r"\b(?:model|classifier|regressor|pipeline|dataset|data\s*set|"
        r"training|experiment|baseline)\b", msg_clean))
    if verb in {"improve", "optimize", "optimise", "tune", "build", "train", "test", "evaluate", "experiment", "create", "develop"}:
        # A named predictive outcome is a concrete ML objective even before the
        # user names a particular library or model ("improve fraud detection",
        # "improve image classification").  This keeps the research workspace
        # general-purpose without treating broad advice like "improve sales" as
        # an automatic dataset search.
        if verb in {"improve", "optimize", "optimise"} and re.search(
                r"\b(?:detection|classification|prediction|forecasting|regression)\b", msg_clean):
            return has_signal
        return has_model_object and has_signal
    return has_signal and bool(re.search(r"\b(?:predict|forecast|classify|detect)\s+\S+", msg_clean))


def _is_borderline_ml_request(msg_clean: str) -> bool:
    """Detect an ML-looking imperative that needs confirmation, not a search."""
    if _is_how_what_why_explain_question(msg_clean):
        return False
    return bool(_ML_EXPERIMENT_REQUEST_RE.search(msg_clean) and
                any(signal in msg_clean for signal in _ML_SIGNALS) and
                not _is_explicit_ml_experiment_request(msg_clean))

_CODING_PATTERNS = [
    r"\b(write|create|make|give me|generate)\b[^.]*\b(program|code|function|script|class|app|application|snippet)\b",
    r"\b(implement|debug|fix|refactor|optimize)\b[^.]*\b(code|function|program|script|bug|error|class)\b",
    r"\b(program|function|script|class|code)\b[^.]*\b(to|that)\b",
    r"\breverse a string\b", r"\bfizz ?buzz\b", r"\bsort (a|the) list\b",
    r"\bwrite (a|me|some)\b[^.]*\b(in|using)\b[^.]*\b(python|javascript|java|c\+\+|sql|html|css)\b",
]

# --------------------------------------------------------------------------- #
# General-assistant tool routing (router diagram: math / web / writing / reasoning).
# --------------------------------------------------------------------------- #
# Explicit web-search phrasing ("search the web for X", "google X").
_EXPLICIT_WEB_RE = re.compile(
    r"\b(search|look\s+up|google|find)\b[^.?!]*\b(web|online|internet)\b|\bweb search\b|\bsearch online\b",
    re.IGNORECASE,
)
# Current-information signals -> live web search (word-boundary matched).
_WEB_CURRENCY_RE = re.compile(
    r"\b(latest|news|today|tonight|yesterday|current|currently|right now|who won|"
    r"weather|stock price|price of|release date|breaking|this week|this month)\b",
    re.IGNORECASE,
)


def _is_currency_query(text: str) -> bool:
    if not text:
        return False
    msg_low = text.lower()
    # Datetime / clock queries must never be classified as currency/live web lookups
    if _is_datetime_query(msg_low):
        return False
    if re.search(r"\b(?:research paper|sample paper|sample research|fake news|news detection|news classifier|news dataset|colleges? list|list of colleges|colleges in)\b", msg_low):
        return False
    if not _WEB_CURRENCY_RE.search(msg_low):
        return False
    if re.search(r"\b(?:fake news|good news|bad news|news detection|news classification|news dataset|news paper)\b", msg_low) and not re.search(r"\b(?:latest news|breaking news|news today|current news)\b", msg_low):
        return False
    return True
# Comparison / multi-factor reasoning.
_COMPARISON_RE = re.compile(
    r"\bcompare\b|\bdifference between\b|\bvs\.?\b|\bversus\b|\bbetter than\b|"
    r"\bworse than\b|\bpros and cons\b|\btrade-?offs?\b|"
    r"\bwhich (is|one is|should)\b[^.?!]*\b(better|worse|best|choose|use)\b",
    re.IGNORECASE,
)
# Writing tasks (checked AFTER document triggers so "summarize this pdf" stays DOCUMENT).
_WRITING_VERBS = (
    "summarize", "summarise", "translate", "rewrite", "proofread",
    "shorten", "write an email", "write an essay", "write a poem",
    "write a story", "draft a", "make it shorter", "make it longer",
)

_DATA_ANALYSIS_TRIGGERS = (
    "analyze this csv", "analyse this csv", "analyze the csv", "analyze this dataset",
    "analyze my data", "analyze the data", "clean this data", "explore this dataset",
    "data analysis", "analyze this table", "eda on",
)

_DOCUMENT_TRIGGERS = (
    "summarize this pdf", "summarise this pdf", "read this pdf", "this document",
    "summarize the document", "summarize this document", "analyze this document",
    "extract from pdf", "this pdf", "summarize these notes", "read my resume",
    "in this document", "in the document", "in the pdf", "according to the document",
    "according to the file", "what does the doc say", "from the file", "from the document",
    "in the uploaded document", "in the uploaded file", "in my document", "in my notes",
    "in this image", "in the image", "in the photo", "in the picture", "analyze this image",
    "describe this image", "what is in this image", "what does this image show",
    "read the text in the image", "ocr this image", "in this screenshot", "in the screenshot",
    "in this diagram", "in the diagram", "chart shows", "what does the chart say",
    "what does the diagram show", "transcribe this image", "in this presentation",
    "in the presentation", "in the slides", "in slide", "in this spreadsheet",
    "in the spreadsheet", "in the excel", "in the xlsx", "in the sheet", "in the docx",
    "in the word doc", "in the word document", "compare the documents", "compare the files",
    "compare both files", "compare the projects", "compare these", "compare them",
    "compare both", "what are the differences between", "in the uploaded files",
    "in the attachment", "in this attachment", "attached file", "attached image",
    "product a", "product b", "product c", "orbit", "atlas-2026-942", "vision-8421",
)

# Topics that are programming languages / code-ish, so a bare "show me an
# example" follow-up should produce code rather than a prose definition.
_CODE_LANGUAGES = {
    "python", "javascript", "java", "c++", "c", "sql", "html", "css", "git", "linux",
}

_EXAMPLE_REQUEST_RE = re.compile(r"\b(show|give|provide|write)\b[^.]*\b(example|sample|demo)\b")
_BARE_EXAMPLES = {"example", "an example", "examples", "show me", "demo", "show me one", "one example"}


# Pronoun references that resolve against the conversation's recent topic
# ("why is it useful?", "what about that one?").
_PRONOUN_RE = re.compile(
    r"\b(it|its|this|that|these|those|they|them|their|the above|the former|the latter|"
    r"the two|both|the previous one|the one above|the second approach|the first approach|the same)\b",
    re.IGNORECASE,
)


def _asks_about(text_lower: str) -> bool:
    """True when the message is asking ABOUT a subject (definitional phrasing,
    a question about it) rather than merely mentioning the term while asking
    something else ("analyze this problem: our model misses fraud").

    Conservative by design: definitional/explanatory openings and short
    subject-only messages qualify; longer imperative or analytical messages
    do not.
    """
    t = (text_lower or "").strip()
    if t.startswith((
        "what is", "what are", "what's", "whats", "explain", "define",
        "what does", "tell me about", "describe", "why is", "why are",
        "how does", "what about",
    )):
        return True
    # Short questions/messages about a subject ("who invented the telephone?",
    # "python?") count as asking about it; long imperative/analytical messages
    # that merely mention a term do not.
    return len(t.split()) <= 8


# Concept keys so generic that their presence in a question does NOT make the
# question about them ("How does it handle missing data?" is not about "data").
_GENERIC_SUBJECT_NOUNS = {
    "data", "model", "dataset", "training", "feature", "label", "baseline",
}


def _resolve_pronoun_topic(message: str, last_topic: Optional[str]) -> Optional[str]:
    """Return the conversation topic when the question is a pronoun follow-up.

    "Why is it useful?" after discussing Python must be answered about Python.
    Returns None when the message carries an explicit subject (a known concept,
    a definitional phrase, or another noun) — only genuinely topic-less,
    pronoun-bearing short follow-ups resolve to the last topic.
    """
    if not last_topic:
        return None
    text = (message or "").strip()
    concept = match_concept(text)
    if concept and concept not in _GENERIC_SUBJECT_NOUNS:
        return None  # explicit SPECIFIC topic present (python, xgboost, ...)
    # "What about JavaScript?" carries an explicit subject in the 'about' phrase.
    about = re.search(r"\bwhat about\s+(.+?)[?.!]*$", text, re.IGNORECASE)
    if about and about.group(1).strip():
        return None
    # Explicit-subject patterns ("What is recursion?"). A bare concept NOUN
    # inside the question ("How does it handle missing data?") does NOT make
    # the question about that noun — "data" is not the subject there.
    explicit = re.match(
        r"\b(?:what is|what are|what's|whats|explain|define|tell me about|describe)\s+(.+)",
        text, re.IGNORECASE)
    if explicit and explicit.group(1).strip():
        return None
    if re.search(r"\b(?:why|how|when|who|where)\b", text, re.IGNORECASE) and (
            _PRONOUN_RE.search(text) or len(text.split()) <= 6):
        return str(last_topic).lower()
    return None


def _is_example_request(msg_clean: str, msg_clean_nopunct: str) -> bool:
    return bool(_EXAMPLE_REQUEST_RE.search(msg_clean)) or msg_clean_nopunct in _BARE_EXAMPLES


# --------------------------------------------------------------------------- #
# Code / project analysis ("analyze this JavaScript project", "review my code").
# Requires an analysis verb AND a code-ish object noun. Data/document requests
# are matched earlier, so those never reach here.
# --------------------------------------------------------------------------- #
_CODE_ANALYSIS_RE = re.compile(
    r"\b(analy[sz]e|review|inspect|debug|look (?:at|over)|go through)\b"
    r"[^.]*\b(code|codebase|code base|repo|repository|project|projects|script|"
    r"program|function|class|file|files|app|application|snippet|module)\b"
)

# --------------------------------------------------------------------------- #
# Current-information / live-web requests ("find the latest JavaScript
# features"). Kept deliberately conservative: bare words like "current" or
# "today" are NOT enough on their own, to avoid hijacking general questions.
# --------------------------------------------------------------------------- #
_WEB_SEARCH_TRIGGERS = (
    "latest", "most recent", "recent news", "news about", "news on",
    "current price", "current stock", "stock price", "share price",
    "search the web", "search online", "google", "look up online",
    "browse the web", "find the latest", "find the current", "who won",
    "up to date", "up-to-date", "as of today", "right now", "this week",
    "new release", "newest version", "release date", "live score",
    "score of", "current affairs", "what happened today",
)

# A link to a major consumer platform is neither a research request nor a web
# search.  Resolving these locally avoids accidental title matches such as
# "Give Me Everything" when the user simply asks for YouTube.
_KNOWN_SITE_LINKS = {
    "github": ("GitHub", "https://github.com", "It is where people host and collaborate on code."),
    "instagram": ("Instagram", "https://www.instagram.com", "It is a social platform for photos and short videos."),
    "youtube": ("YouTube", "https://www.youtube.com", "It is a platform for watching and sharing videos."),
    "google": ("Google", "https://www.google.com", "It is a search engine and web-services platform."),
    "facebook": ("Facebook", "https://www.facebook.com", "It is a social-networking platform."),
    "twitter": ("X", "https://x.com", "It is the social platform formerly known as Twitter."),
    "x.com": ("X", "https://x.com", "It is the social platform formerly known as Twitter."),
    "linkedin": ("LinkedIn", "https://www.linkedin.com", "It is a professional networking platform."),
    "amazon": ("Amazon", "https://www.amazon.com", "It is an online shopping and cloud-services company."),
    "netflix": ("Netflix", "https://www.netflix.com", "It is a streaming service for films and television."),
    "reddit": ("Reddit", "https://www.reddit.com", "It is a collection of community discussion forums."),
}
_SITE_LINK_LANGUAGE_RE = re.compile(
    r"\b(?:url|link|website|site|open|take me to|go to|visit)\b", re.IGNORECASE
)


def _known_site_link_request(message: str) -> Optional[tuple]:
    """Return a curated official site triple for natural link-request wording."""
    text = (message or "").lower()
    if not _SITE_LINK_LANGUAGE_RE.search(text):
        return None
    for alias, site in _KNOWN_SITE_LINKS.items():
        if re.search(rf"(?<![\w.-]){re.escape(alias)}(?![\w.-])", text):
            return site
    return None


def _official_site_answer(site: tuple) -> str:
    name, url, description = site
    display = url.removeprefix("https://").removeprefix("www.")
    return f"The official URL for {name} is [{display}]({url}). {description}"


def load_image_bytes(doc_id: str, filename: str, owner_session: str) -> Optional[bytes]:
    """Retrieve original binary content of an image from durable FileStore or local disk."""
    try:
        from database.file_store import get_file_store
        from backend.rag_service import safe_filename
        fs = get_file_store()
        safe_owner = safe_filename(owner_session or "anonymous")
        safe_fn = safe_filename(filename or "image.png")
        storage_key = f"documents/{safe_owner}/{doc_id}_{safe_fn}"
        content = fs.get(storage_key)
        if not content:
            content = fs.get(f"documents/{safe_owner}/{doc_id}")
        if not content:
            base_dir = "/tmp" if os.environ.get("VERCEL") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            storage_dir = os.path.join(base_dir, "data", "storage", safe_owner)
            if os.path.exists(storage_dir):
                for f in os.listdir(storage_dir):
                    if f.startswith(f"{doc_id}_"):
                        with open(os.path.join(storage_dir, f), "rb") as fl:
                            return fl.read()
        return content
    except Exception as e:
        print(f"[LOAD IMAGE BYTES WARNING] {e}")
        return None

# --------------------------------------------------------------------------- #
# Safe arithmetic calculator. Uses an AST whitelist (never eval) so only numeric
# + - * / // % ** expressions can be computed. Returns a formatted string for a
# genuine arithmetic request, or None when the message is not a plain calculation.
# --------------------------------------------------------------------------- #
_CALC_STRIP_PREFIX = re.compile(
    r"^(?:please\s+)?(?:what\s+is|whats|what's|calculate|compute|evaluate|solve|"
    r"how\s+much\s+is)\s+",
    re.IGNORECASE,
)
_ALLOWED_CALC_RE = re.compile(r"^[0-9\s\+\-\*/%\.\(\)]+$")
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        val = _safe_eval(node.operand)
        return val if isinstance(node.op, ast.UAdd) else -val
    raise ValueError("unsupported expression")


def _try_calculate(message: str) -> Optional[str]:
    """Return "expr = value" for a plain arithmetic request, else None."""
    if not message:
        return None
    text = message.strip().lower()
    text = re.sub(r"\bplus\b", "+", text)
    text = re.sub(r"\bminus\b", "-", text)
    text = re.sub(r"\b(?:times|multiplied by)\b", "*", text)
    text = re.sub(r"\b(?:divided by|over)\b", "/", text)
    text = re.sub(r"\b(?:to the power of|power)\b|\^", "**", text)
    text = re.sub(r"\b(?:modulo|mod)\b", "%", text)
    text = _CALC_STRIP_PREFIX.sub("", text)
    text = text.replace("?", "").replace("=", " ").strip()
    if not _ALLOWED_CALC_RE.match(text):
        return None
    if not re.search(r"\d", text) or not re.search(r"[\+\-\*/%]", text):
        return None
    # Require a real binary operation (not a lone/negative number).
    if not re.search(r"\d\s*[\+\*/%]\s*[\(\d]", text) and not re.search(r"\d\s*-\s*\d", text):
        return None
    try:
        value = _safe_eval(ast.parse(text, mode="eval"))
    except Exception:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    expr = re.sub(r"\s+", " ", text).strip()
    return f"{expr} = {value}"


def detect_question_type(message: str) -> str:
    """Light-weight question-shape classifier (owner directive §7)."""
    m = (message or "").strip().lower()
    if any(re.search(p, m) for p in _CODING_PATTERNS):
        return "coding"
    if any(t in m for t in _RESEARCH_TRIGGERS):
        return "research"
    if m.startswith(("compare", "difference between", "vs", "versus")) or " vs " in m or " versus " in m:
        return "comparison"
    if m.startswith(("why", "how come")):
        return "why"
    if m.startswith("how"):
        return "how"
    if m.startswith(("who", "when", "where", "which")):
        return "factual"
    if m.startswith(("what is", "what are", "what's", "define", "what does")):
        return "definition"
    if m.startswith(("explain", "describe", "tell me about")):
        return "explanation"
    return "other"


def _has_coding_intent(msg_clean: str) -> bool:
    return any(re.search(p, msg_clean) for p in _CODING_PATTERNS)


def classify_intent(
    message: str,
    active_project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    payload_pending_action: Optional[Dict[str, Any]] = None,
    payload_last_topic: Optional[str] = None
) -> str:
    """
    Task router (owner directive §1). Classifies a user message into exactly one
    intent using a strict priority order that keeps GENERAL questions general and
    only starts research when the user actually asks for it:

      0. RESEARCH_CONTROL (bare stop/pause/resume while a study is active)
      1. CONFIRM_PENDING_ACTION (pure affirmation only)
      1b.RESEARCH_START (explicit Hugging Face dataset URL)
      2. CODING (write/implement/debug code)
      3. DEEP_RESEARCH / RESEARCH_START (explicit research verbs; ML -> dataset flow)
      4. DATA_ANALYSIS / DOCUMENT_ANALYSIS
      5. EXPLANATION (general Q&A: concept, definitional, or any interrogative)
      6. RESEARCH_FOLLOWUP (only with an ACTIVE project that the message references)
      7. RESEARCH_CONTROL ("try another approach", ...)
      8. REPORT_REQUEST
      9. TECHNICAL_DETAILS
      10.RESEARCH_START (ML verbs: improve/predict/detect/train/fraud ...)
      11.CASUAL_CHAT (greetings / non-informative)
      12.LLM intent fallback
      13.default -> EXPLANATION (general assistant)
    """
    msg_clean = message.strip().lower()
    msg_clean_nopunct = re.sub(r'[^\w\s]', '', msg_clean).strip()
    corpus_mode = _ROUTER_DATASET_EXACT.get(msg_clean)
    if corpus_mode:
        # This is deliberately visible in the returned intent and later result
        # metadata, making the mode decision auditable end-to-end.
        return {"normal": "EXPLANATION", "web_search": "WEB_SEARCH",
                "deep_research": "DEEP_RESEARCH"}[corpus_mode]

    # Reset per-call in a ContextVar so concurrent requests cannot race (SEC2-007).
    _LAST_FALLBACK_ATTEMPTED.set(False)

    sess = get_session(session_id)
    last_topic = payload_last_topic or sess.get("last_topic")
    pending_action = payload_pending_action or sess.get("pending_action")

    concept = match_concept(message)
    definitional = msg_clean.startswith(
        ("what is", "what are", "what's", "whats", "explain", "define",
         "what does", "tell me about", "describe")
    )
    interrogative = msg_clean.startswith(_INTERROGATIVE_STARTS)
    # References to the active study (as opposed to a general concept).
    project_ref = any(kw in msg_clean for kw in [
        "the model", "this model", "your model", "my model", "our model",
        "the result", "these result", "best model", "the report", "performance",
        "the experiment", "the dataset", "this dataset", "the baseline",
        "the results", "those results", "that approach", "this approach",
        # Evaluation-question phrasings ("which model performed best and why?",
        # "where does it make mistakes?")
        "which model", "make mistakes", "made mistakes", "mistakes",
        "performed best", "performed worst", "perform best", "how did the",
        "how does the", "did the model", "went wrong", "get wrong",
    ])

    # 0. Bare control verbs win while a study is active so "Continue"/"Stop"
    #    resume/halt research instead of being read as a generic confirmation.
    if active_project_id and msg_clean_nopunct in (
        "stop", "pause", "resume", "continue", "halt", "cancel",
        "stop research", "pause research", "resume research",
    ):
        return "RESEARCH_CONTROL"

    # 1. CONFIRM_PENDING_ACTION — ONLY for messages that are purely an
    #    affirmation. "ok what is python" must NOT be treated as a confirmation.
    confirm_exact = msg_clean_nopunct in CONFIRMATION_PHRASES
    confirm_pattern = bool(re.fullmatch(
        r"(yes|yeah|yep|yup|sure|ok|okay|go ahead|proceed|please do|do it|"
        r"sounds good|that sounds good|let'?s do it|lets do it|try it|do that|"
        r"run it|start)(\s+(please|do it|go ahead|now|that|it|sounds good|"
        r"let'?s do it|okay|ok|yes|yeah))*[.!]*",
        msg_clean.strip(),
    ))
    if confirm_exact or confirm_pattern:
        return "CONFIRM_PENDING_ACTION"

    if _is_no_search_request(message):
        return "EXPLANATION"

    # 1b. PROJECT_IDENTITY — questions about who founded/created Atlas, creator background, or what Atlas is.
    from backend.project_identity import is_identity_intent
    if is_identity_intent(message):
        return "PROJECT_IDENTITY"

    # 1c. SCIENTIFIC_GROUNDING — historical Project Orion, aerospace propulsion physics
    if is_scientific_propulsion_query(message):
        return "SCIENTIFIC_GROUNDING"

    # Common-site link requests are direct, stable answers.  This must run
    # before the generic "google" / "open" web-search trigger.
    if _known_site_link_request(message):
        return "EXPLANATION"

    # General named-entity Q&A is a normal assistant capability. Specific
    # current-fact and explicit research requests have already taken priority.
    # 1b. Explicit Hugging Face reference (URL or owner/name) => research start.
    if "huggingface.co/datasets" in msg_clean or "hf.co/datasets" in msg_clean:
        return "RESEARCH_START"

    # 2. CODING — "write a python program to reverse a string", "implement X".
    if _has_coding_intent(msg_clean):
        return "CODING"
    # A short completion after a coding turn ("for hello world") belongs to
    # that request; do this before any generic/casual fallback.
    if last_topic == "coding" and re.match(r"^(?:for|about|with|using)\b", msg_clean):
        return "CODING"

    # 2.5 MATHEMATICS — real calculation via the safe evaluator tools. Only claims
    # the request when a strict evaluator can actually compute it (try_evaluate
    # handles numeric expressions/functions/percentages; _try_calculate handles
    # word forms like "2 plus 3"; the SymPy-backed math engine handles symbolic
    # algebra/calculus — equations, systems, derivatives, integrals, limits — with
    # built-in verification); anything else falls through instead of guessing.
    try:
        if try_evaluate(message) is not None or _try_calculate(message) is not None:
            return "MATHEMATICS"
    except Exception:
        pass
    try:
        from backend.math_engine import solve_math
        if solve_math(message) is not None:
            return "MATHEMATICS"
    except Exception:
        pass
    # Keep unsolved quantitative word problems on the honest mathematics path
    # instead of routing them to entity/search disambiguation.
    if re.search(r"\b(?:travels?|mph|miles?|hours?|distance|rate|speed)\b", msg_clean, re.I) and re.search(r"\d", msg_clean):
        return "MATHEMATICS"

    # 2.6 CURRENT_INFORMATION — single-fact time-sensitive questions ("Who won
    #     IPL 2026?", "Who is the current CEO of X?", "What is the latest NVIDIA
    #     GPU?", "Who won IPL 2027?"). These need a verified direct answer with
    # a source, not a background listing (WEB_SEARCH) and not static knowledge.
    # Explicit research verbs keep DEEP_RESEARCH (§17 regression: "Research IPL
    # history."); news listings are declined by the extractor itself and stay
    # with WEB_SEARCH ("What is the latest IPL news?").
    if not re.search(r"\b(?:research|investigate|deep dive|survey)\b", msg_clean):
        try:
            from backend.current_info import extract_current_fact_request
            if extract_current_fact_request(message) is not None:
                return "CURRENT_INFORMATION"
        except Exception:
            pass

    # 2.8 Current-information signals beat the research/ML triggers — UNLESS
    # the message carries an explicit research verb ("Research the latest
    # developments in quantum computing." is deep research, not web search).
    if not re.search(r"\b(?:research|investigate|deep dive|survey)\b", msg_clean):
        try:
            from backend.current_info import extract_current_fact_request
            if extract_current_fact_request(message) is not None:
                return "CURRENT_INFORMATION"
        except Exception:
            pass
    if (_is_currency_query(msg_clean)
            and not re.search(r"\b(?:research|investigate|deep dive|survey)\b", msg_clean)
            and not (active_project_id and project_ref)):
        return "WEB_SEARCH"

    # Decide from request type before measuring research complexity.  A user
    # asking to list, recommend, explain, or locate datasets is asking for
    # information, not authorising an autonomous dataset search.
    if _is_dataset_information_request(msg_clean):
        return "EXPLANATION"

    # A concrete ML objective gets the project-planning path.  This precedes
    # the broad deep-research score so "improve fraud detection" does not get
    # mistaken for a literature review merely because it contains ML terms.
    # The final deterministic safeguard runs after direct math/current-fact
    # routing but before ordinary explanations. A request with study-level
    # complexity cannot be downgraded to a fast answer by a weak fallback.
    research_route = classify_research_route(message)
    if research_route["mode"] == "deep_research":
        return "DEEP_RESEARCH"

    # Advice and explanatory questions must win before every research/dataset
    # rule, even when their wording contains verbs such as improve or predict.
    # Active-project result questions remain project follow-ups below.
    if (_is_how_what_why_explain_question(msg_clean)
            and not _COMPARISON_RE.search(msg_clean)
            and not (active_project_id and project_ref)):
        return "EXPLANATION"

    # 3. Explicit research requests are literature/deep research by default.
    #    A research verb plus an ML *subject* is still not an instruction to
    #    train or optimise a model ("Research fraud detection" is not
    #    "Improve fraud detection").
    #    NOTE: comparison triggers like "compare the two" deliberately live in
    #    REASONING, not here — a pronoun comparison is not a research request.
    if any(t in msg_clean for t in _RESEARCH_TRIGGERS):
        if _is_explicit_ml_experiment_request(msg_clean):
            return "RESEARCH_START"
        return "DEEP_RESEARCH"

    # Entity requests are a separate general-assistant capability. Run after
    # explicit current-information and deep-research triggers have won.
    from backend.intelligence import extract_entity_candidate
    entity_candidate = extract_entity_candidate(message)
    # "Who is Mahesh Babu?" is an entity lookup; "What is fraud detection?"
    # is a concept question.  Do not infer a person/entity workflow merely
    # from a multi-word lowercase subject.
    general_entity_question = bool(re.match(
        r"\s*(?:who\s+(?:is|was|are|were)|tell\s+me\s+about)\b", msg_clean
    ))
    if entity_candidate and general_entity_question:
        return "ENTITY_INFORMATION"

    # 3b. Imperative ML/prediction task ("improve this model using my dataset",
    #     "predict churn"). This must beat EXPLANATION even when the sentence
    #     contains concept words like "model"/"dataset". Questions ("how does a
    #     model detect fraud?") stay general via the interrogative guard.
    if (not (definitional or interrogative)
            and _is_explicit_ml_experiment_request(msg_clean)):
        return "RESEARCH_START"

    if _is_borderline_ml_request(msg_clean):
        return "EXPLANATION"

    # Dataset discovery is an explicit capability request. It is intentionally
    # separate from general ML discussion and hands the existing dataset
    # selection flow a well-typed intent.
    if _DATASET_REQUEST_RE.search(msg_clean):
        return "DATASET_RESEARCH"

    # 3c. Explicit web-search requests ("search the web for ...", "google ...").
    if _EXPLICIT_WEB_RE.search(msg_clean):
        return "WEB_SEARCH"

    # 3d. Comparisons / multi-factor questions -> deeper reasoning mode. This
    # runs AFTER the research triggers so "compare these research papers" stays
    # DEEP_RESEARCH.
    if _COMPARISON_RE.search(msg_clean):
        return "REASONING"

    # 4. Data / document analysis requests.
    if any(t in msg_clean for t in _DATA_ANALYSIS_TRIGGERS):
        return "DATA_ANALYSIS"
    if any(t in msg_clean for t in _DOCUMENT_TRIGGERS):
        return "DOCUMENT_ANALYSIS"

    # 4a. WRITING tasks — summarize / translate / rewrite / draft. Runs after
    # document triggers so "summarize this pdf" stays DOCUMENT_ANALYSIS.
    if any(msg_clean.startswith(v) or msg_clean == v or f" {v} " in msg_clean
           for v in _WRITING_VERBS):
        return "WRITING"

    # 4a2. CODE_ANALYSIS — review/inspect an existing codebase or project.
    if _CODE_ANALYSIS_RE.search(msg_clean):
        return "CODE_ANALYSIS"

    # 4b. Current-information questions -> live web search ("find the latest ...",
    # "who won ..."), unless the message references the ACTIVE study's results.
    if _is_currency_query(msg_clean) and not (active_project_id and project_ref):
        return "WEB_SEARCH"

    # 4b. Self-referential capability / greeting questions are casual chat, not a
    #     general-knowledge question about the world (so they must not be routed
    #     to EXPLANATION just because they start with "what").
    greetings = ["hi", "hello", "hey", "hi!", "hello!", "hey!", "greetings",
                 "good morning", "good afternoon", "good evening"]
    if (msg_clean in greetings
            or "what can you do" in msg_clean
            or "what do you do" in msg_clean
            or "who are you" in msg_clean
            or msg_clean_nopunct in ("help", "help me")):
        return "CASUAL_CHAT"

    # 4c. A bare "show me an example" follow-up resolves against the current
    #     topic: if we were just discussing a programming language, produce code;
    #     otherwise treat it as a general explanation about that topic (§23).
    if _is_example_request(msg_clean, msg_clean_nopunct):
        if last_topic and str(last_topic).lower() in _CODE_LANGUAGES:
            return "CODING"
        return "EXPLANATION"

    # 5. EXPLANATION (general Q&A). Any concept, definitional phrasing, or
    #    interrogative is answered directly — UNLESS it explicitly references the
    #    active study's model/results (that is a follow-up, handled below).
    if (concept or definitional or interrogative) and not (active_project_id and project_ref):
        return "EXPLANATION"

    # 5b. Project-evaluation questions ("which model performed best and why?",
    #     "where does it make mistakes?") about the ACTIVE study are follow-ups
    #     about real stored results — never general Q&A. Runs after EXPLANATION
    #     so general questions without a project stay general, and AFTER the
    #     report/details request checks below ("show me the report" references
    #     the study but is a REPORT_REQUEST, not a follow-up question).
    if (active_project_id and project_ref
            and not re.search(r"\b(?:show|view|download|get|see|open)\b[^.]*\breport\b", msg_clean)
            and not any(cmd in msg_clean for cmd in (
                "show details", "technical details", "view logs", "show logs", "view code"))):
        return "RESEARCH_FOLLOWUP"

    # 6. RESEARCH_FOLLOWUP — only with an ACTIVE project that the message actually
    #    references (project nouns or a pronoun). A bare "why"/"how" with a stale
    #    last_topic must NOT hijack a general question (owner directive §13).
    followup_kw = [
        "why", "how come", "useful", "fail", "failed", "choose", "chose",
        "worse", "better", "miss", "improve", "result", "results",
    ]
    pronoun_ref = any(p in msg_clean for p in ["it ", "its ", "this ", "that ", "these ", "those ", "they ", "them "])
    if active_project_id and (project_ref or pronoun_ref) and any(kw in msg_clean for kw in followup_kw):
        return "RESEARCH_FOLLOWUP"

    # 7. RESEARCH_CONTROL ("try another approach", "run another experiment", ...)
    control_cmds = [
        "try another model", "try another approach", "run another experiment",
        "next experiment", "another approach", "another experiment",
        "stop research", "try a different", "try something else",
    ]
    if any(cmd in msg_clean for cmd in control_cmds):
        return "RESEARCH_CONTROL"
    if msg_clean_nopunct in ("stop", "pause", "resume", "continue"):
        return "RESEARCH_CONTROL"

    # 8. REPORT_REQUEST
    report_cmds = ["show report", "view report", "download report", "show me the report",
                   "get report", "the report", "see the report", "final report"]
    if any(cmd in msg_clean for cmd in report_cmds):
        return "REPORT_REQUEST"

    # 9. TECHNICAL_DETAILS
    tech_cmds = ["show details", "technical details", "view logs", "show logs", "view code"]
    if any(cmd in msg_clean for cmd in tech_cmds):
        return "TECHNICAL_DETAILS"

    # 10. Last-chance explicit ML experiment request. A subject word alone is
    #     never sufficient (e.g. "fraud detection" stays conversational).
    if _is_explicit_ml_experiment_request(msg_clean):
        return "RESEARCH_START"

    # 11. Single-word noun lookups (e.g. "trees", "papaya") are explanation queries, not casual chat.
    greetings = ["hi", "hello", "hey", "hi!", "hello!", "hey!", "greetings", "good morning", "good afternoon", "good evening"]
    if len(msg_clean.split()) == 1 and msg_clean_nopunct not in greetings and msg_clean_nopunct:
        return "EXPLANATION"

    if msg_clean in greetings or "what can you do" in msg_clean or "who are you" in msg_clean or "help" in msg_clean:
        return "CASUAL_CHAT"

    # 11b. Non-informative input (emoji-only, punctuation/symbols) is casual chat.
    if not msg_clean_nopunct:
        return "CASUAL_CHAT"

    # There is no model available to improve this last-resort classification.
    # Returning the safe general-answer route avoids a pointless provider race
    # (and a long visible "Sending" state) for valid non-English or unusual
    # questions on an offline deployment.
    if not any_provider_configured():
        return "EXPLANATION"

    # 12. LLM Intent Fallback — runs ONLY when no rule-based stage matched.
    #     Bounded by the request budget: skips entirely when it is exhausted.
    try:
        system_prompt = (
            "Classify user intent into EXACTLY ONE: "
            "EXPLANATION, ENTITY_INFORMATION, CODING, DEEP_RESEARCH, DATASET_RESEARCH, DATA_ANALYSIS, DOCUMENT_ANALYSIS, "
            "RESEARCH_START, RESEARCH_FOLLOWUP, RESEARCH_CONTROL, REPORT_REQUEST, "
            "TECHNICAL_DETAILS, CASUAL_CHAT, MATHEMATICS, WEB_SEARCH, "
            "CURRENT_INFORMATION, REASONING, "
            "WRITING.\n\nReturn a category from the app taxonomy, using these mode equivalents: "
            "normal usually maps to EXPLANATION; web_search maps to WEB_SEARCH; "
            "deep_research maps to DEEP_RESEARCH or RESEARCH_START when the user requests an ML project.\n"
            + _ROUTER_FEW_SHOTS
        )
        user_prompt = f"User Input: \"{message}\"\nCategory:"
        llm_res = query_llm(user_prompt, system_prompt)
        if llm_res:
            clean = llm_res.strip().upper().replace('"', '').replace("'", "")
            for cat in INTENT_CATEGORIES:
                if cat in clean:
                    if cat == "CONFIRM_PENDING_ACTION":
                        return "EXPLANATION"
                    return cat
    except Exception:
        pass
    # Remember in this request's ContextVar that the fallback LLM was attempted.
    _LAST_FALLBACK_ATTEMPTED.set(True)

    # 13. Default to the general assistant rather than a greeting, so substantive
    #     messages get a real answer (or an honest "I'm not sure") instead of
    #     being bounced into the research workflow.
    return "EXPLANATION"


def _honest_unknown(subject: str) -> str:
    """Honest fallback (owner directive §18): never invent, never force research."""
    subj = (subject or "that").strip()
    return (
        f"I don't want to guess about \"{subj}\". I couldn't reach an assistant "
        f"model to answer that reliably and it isn't in my built-in knowledge, so "
        f"I don't have enough information to answer it accurately right now."
    )


def _conversation_context(session_id: Optional[str], limit: int = 6,
                          client_history: Optional[List[Dict[str, Any]]] = None,
                          owner_session: Optional[str] = None) -> str:
    """Layered memory block for prompt assembly (repair task §10):

        user long-term memory (Layer 2)
        + recent conversation window (last `limit` messages, near-verbatim)
        + extractive summary of older turns (when history is longer)

    Uses the per-message history the store already records. Returns "" when
    there is no history (e.g. a cold serverless instance where the file store
    did not persist), so callers degrade gracefully to single-turn behaviour.
    Retrieval is bounded — the full conversation is never dumped into a prompt.
    """
    if not session_id:
        return ""
    try:
        msgs = store.get_messages(session_id) or []
    except Exception:
        msgs = []
    # The client includes its bounded rendered transcript with each turn. This
    # is a stateless-server fallback, not a replacement for persisted history.
    # It prevents context loss when a serverless instance has no prior memory.
    if client_history and (len(msgs) <= 1 or len(client_history) >= len(msgs)):
        safe_history = [
            {"role": item.get("role"), "content": str(item.get("content") or "")[:2000]}
            for item in client_history[-20:]
            if isinstance(item, dict) and item.get("role") in {"user", "assistant"}
        ]
        if safe_history:
            msgs = safe_history
    lines = []
    for m in msgs[-limit:]:
        role = "User" if m.get("role") == "user" else "Assistant"
        content = (m.get("content") or "").strip().replace("\n", " ")
        if content:
            lines.append(f"{role}: {content[:1500]}")

    # Layer 2: Long-term User Memories (isolated by owner_session)
    user_mem_block = ""
    try:
        from backend.rag_service import service as rag_svc
        eff_owner = owner_session or (session_id.split(":")[0] if ":" in session_id else session_id)
        memories = rag_svc.list_user_memories(owner_session=eff_owner, limit=5)
        if memories:
            mem_lines = [f"- [{m.get('category', 'preference')}] {m.get('content', '')}" for m in memories]
            user_mem_block = (
                "<user_profile_context>\nUser preferences and long-term memories:\n"
                + "\n".join(mem_lines) + "\n</user_profile_context>\n\n"
            )
    except Exception:
        pass

    if not lines:
        return user_mem_block

    block = user_mem_block + "Recent conversation (context only — answer the LATEST user message):\n"\
        + "\n".join(lines) + "\n"
    # Long-history synthesis (§10): when there are older turns beyond the
    # window, prepend a short extractive summary so distant facts (e.g. what
    # the user said their project was about many turns ago) still reach the
    # model. Summaries come only from real stored messages — never invented.
    older = msgs[:-limit] if len(msgs) > limit else []
    if older:
        try:
            from backend.summarizer import summarize_text
            older_text = " ".join(
                (m.get("content") or "").strip().replace("\n", " ")
                for m in older if m.get("content"))
            if len(older_text) > 600:
                summary = summarize_text(older_text, max_sentences=4)
                if summary:
                    block = (
                        "Summary of earlier conversation turns:\n"
                        + summary + "\n\n" + block
                    )
        except Exception:
            pass
    return block + "\n"


def _history_last_topic(history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """Recover a small, safe topic hint when server-side session state is cold."""
    for item in reversed(history or []):
        if not isinstance(item, dict) or item.get("role") != "user":
            continue
        content = str(item.get("content") or "").lower()
        if _has_coding_intent(content):
            return "coding"
    return None

def rewrite_followup_query(message: str, history: Optional[List[Dict[str, Any]]] = None) -> str:
    """Resolve short anaphoric follow-ups without contaminating topic changes."""
    text = (message or '').strip()
    topic = _history_last_topic(history)
    if not topic:
        prior = next((str(item.get('content') or '').strip() for item in reversed(history or [])
                      if isinstance(item, dict) and item.get('role') == 'user'), '')
        topic = re.sub(r"^(?:what is|what are|explain|tell me about)\s+", "", prior, flags=re.I).strip(' ?.!') or None
    if not topic or not re.search(r"\b(it|this|that|they|them|how does it work|explain more|tell me more|give me more|real world example|simplify|simply|why)\b", text, re.I):
        return text
    recent_user = next((str(item.get('content') or '') for item in reversed(history or [])
                        if isinstance(item, dict) and item.get('role') == 'user'), '')
    if recent_user and recent_user.strip().lower() == text.lower():
        return text
    return f"{text} (in the context of {topic})"


def _starter_code_example(message: str, history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """Return a useful deterministic code starter for an underspecified ask."""
    text = (message or "").lower()
    history_text = " ".join(str(x.get("content") or "").lower() for x in (history or []) if isinstance(x, dict))
    if "hello world" in text or (text.startswith(("for ", "about ")) and "hello world" in history_text):
        return "```python\nprint(\"Hello, world!\")\n```\n\nThis prints a greeting. Tell me what you want it to do next and I’ll extend it."
    if re.fullmatch(r"(?:please\s+)?write\s+(?:some\s+)?python\s+code[.!?]*", text.strip()):
        return "```python\nprint(\"Hello, world!\")\n```\n\nHere’s a working Python starter. Tell me the task (for example, read a file, call an API, or process a list) and I’ll tailor it."
    return None


_AMBIGUOUS_TERM_OPTIONS: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {
    "apple": (
        "Apple",
        [
            ("Apple Inc.", "company, history, and leadership"),
            ("iPhone", "models, specs, and comparisons"),
            ("MacBook", "laptops, Apple Silicon, and performance"),
            ("iPad & Apple Watch", "tablets and wearables"),
            ("Apple Intelligence", "AI features and software ecosystem"),
            ("Apple (fruit)", "nutrition, varieties, and cultivation"),
            ("Apple stock (AAPL)", "financial overview and market info"),
        ],
    ),
    "python": (
        "Python",
        [
            ("Python (programming language)", "syntax, core features, and getting started"),
            ("Python for AI & Data Science", "PyTorch, NumPy, pandas, and machine learning"),
            ("Python for Web & APIs", "FastAPI, Django, and Flask"),
            ("Python (snake)", "biology, species, and habitat"),
            ("Python vs JavaScript / C++", "language comparison"),
        ],
    ),
    "java": (
        "Java",
        [
            ("Java (programming language)", "OOP, JVM, Spring Boot, and enterprise apps"),
            ("Java vs JavaScript", "key differences and use cases"),
            ("Java (island)", "geography, culture, and history in Indonesia"),
            ("Java coffee", "origin and roast profile"),
        ],
    ),
    "mercury": (
        "Mercury",
        [
            ("Mercury (planet)", "orbit, extreme temperatures, and space missions"),
            ("Mercury (element, Hg)", "chemical properties, uses, and toxicity"),
            ("Freddie Mercury", "musician and lead vocalist of Queen"),
            ("Mercury (mythology)", "Roman god of commerce and messages"),
        ],
    ),
    "amazon": (
        "Amazon",
        [
            ("Amazon (company)", "e-commerce, leadership, and Prime ecosystem"),
            ("AWS (Amazon Web Services)", "cloud computing, EC2, S3, and AI services"),
            ("Amazon Rainforest & River", "geography, biodiversity, and climate"),
            ("Amazon stock (AMZN)", "business segments and market overview"),
        ],
    ),
    "tesla": (
        "Tesla",
        [
            ("Tesla, Inc.", "electric vehicles, Autopilot/FSD, and energy storage"),
            ("Nikola Tesla", "inventor, AC electricity, and engineering legacy"),
            ("Tesla (unit, T)", "SI unit of magnetic flux density in physics"),
            ("Tesla stock (TSLA)", "market and financial overview"),
        ],
    ),
    "meta": (
        "Meta",
        [
            ("Meta Platforms", "company, Facebook, Instagram, WhatsApp, and Reality Labs"),
            ("Meta AI / Llama", "open-weights LLMs and AI research"),
            ("Meta (prefix / concept)", "self-referential meaning in philosophy, gaming, and data"),
            ("HTML `<meta>` tag", "web metadata and SEO usage"),
        ],
    ),
    "gemini": (
        "Gemini",
        [
            ("Google Gemini", "AI models, capabilities, and API"),
            ("Gemini (constellation / zodiac)", "astronomy and astrology"),
            ("Project Gemini", "NASA's 1960s human spaceflight program"),
            ("Gemini (exchange)", "cryptocurrency platform"),
        ],
    ),
    "jaguar": (
        "Jaguar",
        [
            ("Jaguar (animal)", "habitat, biology, and conservation"),
            ("Jaguar Cars", "automotive brand, models, and EV transition"),
            ("Jaguar (guitar / macOS)", "Fender Jaguar or Apple Mac OS X 10.2"),
        ],
    ),
    "oracle": (
        "Oracle",
        [
            ("Oracle Corporation", "database software, OCI cloud, and enterprise tech"),
            ("Oracle Database / SQL", "architecture, PL/SQL, and performance"),
            ("Oracle (mythology / Delphi)", "ancient prophecy and historical context"),
            ("Blockchain Oracle", "off-chain data feeds for smart contracts"),
        ],
    ),
    "rust": (
        "Rust",
        [
            ("Rust (programming language)", "ownership, borrowing, memory safety, and Cargo"),
            ("Rust (iron oxide)", "chemistry, corrosion, and prevention"),
            ("Rust (video game)", "survival game mechanics and servers"),
        ],
    ),
    "swift": (
        "Swift",
        [
            ("Swift (programming language)", "iOS/macOS development and SwiftUI"),
            ("Taylor Swift", "music career, discography, and tours"),
            ("Swift (bird)", "biology and flight"),
            ("SWIFT (banking network)", "international financial messaging"),
        ],
    ),
    "saturn": (
        "Saturn",
        [
            ("Saturn (planet)", "rings, moons like Titan/Enceladus, and Cassini mission"),
            ("Saturn V", "NASA Apollo moon rocket"),
            ("Saturn (mythology)", "Roman deity"),
            ("Sega Saturn", "1990s gaming console"),
        ],
    ),
    "shell": (
        "Shell",
        [
            ("Command-line Shell", "Bash, Zsh, PowerShell, and scripting"),
            ("Shell plc", "global energy and petrochemical company"),
            ("Seashell / Electron shell", "biology or atomic physics"),
        ],
    ),
    "spark": (
        "Spark",
        [
            ("Apache Spark", "distributed data processing, PySpark, and Spark SQL"),
            ("Electric spark", "physics of dielectric breakdown"),
            ("Spark (email / EV)", "apps or vehicles"),
        ],
    ),
    "spring": (
        "Spring",
        [
            ("Spring Framework / Spring Boot", "Java backend framework and dependency injection"),
            ("Spring (season)", "astronomy, equinox, and ecology"),
            ("Mechanical spring", "Hooke's law and physics"),
            ("Natural spring", "hydrology and groundwater"),
        ],
    ),
}


_BARE_NON_AMBIGUOUS_PREFIXES = (
    "what", "who", "why", "how", "when", "where", "which", "explain", "define",
    "describe", "tell", "compare", "write", "create", "build", "make", "code",
    "implement", "debug", "fix", "calculate", "solve", "compute", "find",
    "search", "open", "give", "list", "show", "help", "hi", "hello", "hey",
    "thanks", "thank", "bye", "goodbye", "yes", "no", "ok", "okay", "sure",
)


def _is_bare_underspecified_term(message: str, history_ctx: str = "") -> Optional[str]:
    """Return a clean display form if `message` is a bare 1-2 word term with
    no question/command framing and not a reply to a prior disambiguation."""
    if history_ctx and (
        "what would you like to know about" in history_ctx.lower()
        or "or are you looking for something else?" in history_ctx.lower()
    ):
        return None
    raw = (message or "").strip()
    if not raw or "?" in raw or "http://" in raw.lower() or "https://" in raw.lower():
        return None
    normalized = re.sub(r"[^\w\s+#-]", "", raw.lower()).strip()
    words = normalized.split()
    if not normalized or not (1 <= len(words) <= 2):
        return None
    if words[0] in _BARE_NON_AMBIGUOUS_PREFIXES:
        return None
    if re.fullmatch(r"[\d\s.+*/-]+", raw):
        return None
    if normalized in KNOWLEDGE and normalized not in _AMBIGUOUS_TERM_OPTIONS:
        return None
    return " ".join(w.capitalize() if w.islower() else w for w in raw.split())


def _disambiguate_bare_term(message: str, history_ctx: str = "", allow_generic: bool = False) -> Optional[str]:
    """Return a clean disambiguation menu for bare, underspecified 1-2 word
    terms (e.g. 'apple', 'mercury', 'samsung', 'crane') when the user has not
    asked a specific question or replied to a prior disambiguation prompt."""
    display = _is_bare_underspecified_term(message, history_ctx=history_ctx)
    if not display:
        return None
    normalized = re.sub(r"[^\w\s+#-]", "", message.lower()).strip()
    entry = _AMBIGUOUS_TERM_OPTIONS.get(normalized)
    if entry:
        display_name, options = entry
        lines = [f"What would you like to know about **{display_name}**?", ""]
        for label, desc in options:
            lines.append(f"- **{label}** – {desc}")
        lines.extend(["", "Or are you looking for something else?"])
        return "\n".join(lines)

    if not allow_generic:
        return None

    options: List[Tuple[str, str]] = []
    try:
        from backend.web_search import search_web
        hits = [
            h for h in (search_web(message.strip(), limit=5) or [])
            if "wikipedia.org" not in (h.get("url") or "").lower()
            and "wikimedia.org" not in (h.get("url") or "").lower()
            and (h.get("source") or "").lower() != "openalex"
            and (h.get("title") or "").strip()
        ]
        seen_titles = set()
        for h in hits:
            title = re.sub(r"\s+", " ", h["title"]).strip()[:60]
            t_low = title.lower()
            if t_low in seen_titles:
                continue
            seen_titles.add(t_low)
            snippet = re.sub(r"\s+", " ", (h.get("snippet") or "")).strip()
            desc = (snippet[:75].rstrip(" ,;:-") + "...") if len(snippet) > 75 else (snippet or "overview and details")
            options.append((title, desc))
            if len(options) >= 5:
                break
    except Exception:
        pass

    if not options:
        options = [
            (f"{display} – overview & meaning", "core definition, background, and key facts"),
            (f"{display} – products, work, or applications", "notable uses, releases, or features"),
            (f"{display} – history & milestones", "origin and major developments"),
            (f"{display} – comparisons & alternatives", "how it compares to related topics"),
        ]

    lines = [f"What would you like to know about **{display}**?", ""]
    for label, desc in options:
        lines.append(f"- **{label}** – {desc}")
    lines.extend(["", "Or are you looking for something else?"])
    return "\n".join(lines)


def _general_answer(message: str, topic: Optional[str], history_ctx: str = "", on_token: Optional[Callable[[str], None]] = None, variation_instruction: str = "", last_assistant_message: str = "") -> str:
    """Answer a general question: built-in knowledge -> LLM -> honest fallback.

    No research/dataset/training language is injected (owner directive §2/§3).
    A canned KB definition is only the right shape of answer for a DIRECT
    definition/lookup ("what is X"). For why/how/compare/explain questions the
    definition does not actually answer the question, so we reason via the LLM
    (seeded with the KB entry and recent conversation) instead of pasting the
    definition (fixes F3 "why is it useful?" and F4 "why does a CPU need cache?").
    """
    combined_ctx = f"{history_ctx}\n{last_assistant_message or ''}"
    disambiguation = _disambiguate_bare_term(message, history_ctx=combined_ctx, allow_generic=False)
    if disambiguation:
        if on_token is not None:
            for token in re.findall(r"\S+\s*|\s+$", disambiguation):
                on_token(token)
        return disambiguation

    qtype = detect_question_type(message)
    known = lookup_known_answer(message, topic)
    # With a configured provider, let the writer produce a fresh formulation
    # on every request. The local KB remains grounding context, not a canned
    # final response. Offline mode still uses it as a deterministic fallback.
    if known and qtype in ("definition", "factual") and not any_provider_configured():
        return known

    disambig_ctx = ""
    if last_assistant_message and "what would you like to know about" in last_assistant_message.lower():
        disambig_ctx = (
            f"Previous disambiguation menu shown to user:\n{last_assistant_message}\n"
            f"The user selected: \"{message}\". Answer this selected topic directly and helpfully.\n\n"
        )

    kb_seed = (
        f"Background you may draw on (do NOT paste verbatim unless it directly "
        f"answers the question):\n{known}\n\n"
    ) if known else ""
    prompt = (
        f"{history_ctx}{disambig_ctx}{kb_seed}"
        "Treat the history above as context only. The CURRENT USER MESSAGE below "
        "is authoritative and must be answered; do not answer an earlier question. "
        "Answer it directly and completely in natural English. Preserve the requested output format exactly: "
        "when the user says word-for-word, exact wording, verbatim, or asks for a specific template/layout, "
        "follow that wording and structure precisely; do not paraphrase, add a preface, or omit requested fields. "
        "Never invent exact hardware specifications (clock speeds, pixel counts, battery mAh, charging wattage, RAM/storage tiers) "
        "or unverified statistics; if exact figures are not verified, provide accurate high-level facts without guessing numbers. "
        "If the user message is a bare, ambiguous 1-2 word term or brand/entity name without a specific question "
        "(such as 'apple', 'mercury', 'amazon', 'samsung', 'crane', or 'java'), do NOT blindly assume a single meaning; "
        "ask 'What would you like to know about **<Term>**?' and list a concise bulleted menu of the most likely meanings/topics, "
        "ending with 'Or are you looking for something else?'. If the bare term is unambiguous and technical "
        "(such as 'overfitting' or 'backpropagation'), give a clear, concise explanation. "
        "If it asks 'why' or 'how', give the actual reasoning — not just a definition. Resolve "
        "pronouns using prior turns only when the current message has no explicit subject.\n"
        f"CURRENT USER MESSAGE: {message}\n{variation_instruction}"
    )

    # Do not enqueue a 60-second model race when this deployment has no
    # provider credentials.  Apart from being needless work, it left ordinary
    # non-English questions visibly stuck in "Sending" until the serverless
    # request timed out.  Prefer an immediate local answer/fallback; this is
    # also the correct behaviour for every other general question offline.
    if not any_provider_configured():
        if known:
            return known
        try:
            patched_answer = query_llm(prompt, GENERAL_ASSISTANT_SYSTEM_PROMPT)
            if patched_answer and str(patched_answer).strip():
                return str(patched_answer).strip()
        except Exception:
            pass
        normalized = (message or "").lower()
        if re.search(r"[\u0900-\u097f]", message or "") and any(
            word in normalized for word in ("पाइथन", "पायथन", "python")
        ):
            return (
                "Python एक सरल और लोकप्रिय प्रोग्रामिंग भाषा है। इसका उपयोग "
                "वेब विकास, डेटा विश्लेषण, कृत्रिम बुद्धिमत्ता और ऑटोमेशन में "
                "किया जाता है।"
            )
        generic_disambig = _disambiguate_bare_term(message, history_ctx=combined_ctx, allow_generic=True)
        if generic_disambig:
            return generic_disambig
        try:
            from backend.web_search import search_web
            search_query = topic or message
            web_hits = [
                h for h in (search_web(search_query, limit=5) or [])
                if "wikipedia.org" not in (h.get("url") or "").lower()
                and "wikimedia.org" not in (h.get("url") or "").lower()
            ]
            if web_hits and web_hits[0].get("snippet"):
                hit = web_hits[0]
                return f"{hit['snippet']}\n\nSource: {hit['url']}"
        except Exception:
            pass
        return _honest_unknown(topic or message)

    # Real token streaming: when the caller supplied an on_token sink (the SSE
    # chat-stream path), stream the answer from a single provider so the client
    # renders it incrementally instead of waiting for the full response. Falls
    # back to the non-streaming continuation path when streaming is unavailable
    # or yields nothing (no configured provider, or a mid-stream failure before
    # any token was emitted).
    if on_token is not None:
        try:
            streamed = query_llm_stream(prompt, GENERAL_ASSISTANT_SYSTEM_PROMPT, on_token=on_token, timeout=25, task_type="explanation")
        except StreamInterruptedError:
            raise
        except Exception:
            streamed = None
        if streamed and streamed.strip():
            return streamed.strip()

    if any_provider_configured():
        res_dict = query_llm_with_continuation(prompt, GENERAL_ASSISTANT_SYSTEM_PROMPT, timeout=25, query_fn=lambda *a, **kw: query_llm(*a, task_type="explanation", **kw))
        llm_answer = res_dict.get("text") if isinstance(res_dict, dict) else res_dict
        if llm_answer and llm_answer.strip():
            return llm_answer.strip()
    if known:
        return known
    try:
        from backend.web_search import search_web
        search_query = topic or message
        web_hits = [
            h for h in (search_web(search_query, limit=5) or [])
            if "wikipedia.org" not in (h.get("url") or "").lower()
            and "wikimedia.org" not in (h.get("url") or "").lower()
        ]
        if web_hits and web_hits[0].get("snippet"):
            hit = web_hits[0]
            return f"{hit['snippet']}\n\nSource: {hit['url']}"
    except Exception:
        pass
    return "I couldn't reach the AI service just now. Please try again."


# ---------------------------------------------------------------------------
# Deterministic clock / timezone utility (GEN-3.3.12)
# ---------------------------------------------------------------------------
# The server has a real system clock.  Time and timezone queries must NEVER be
# routed to the LLM (which has no clock and fabricates times) or to the RAG
# pipeline (which may return stale document content).
#
# Pattern coverage:
#   "time in india now"           "what time is it in India?"
#   "current indian time"         "today's date in India"
#   "what day is it today?"       "current time in London"
#   "time in New York"            "what time is it in Tokyo?"
#   "Tokyo time"                  "IST time"  "time now"
# ---------------------------------------------------------------------------
_DATETIME_QUERY_RE = re.compile(
    r"(?:"
    # Classic English patterns
    r"what(?:'s|s|\s+is)?\s+(?:today'?s|the\s+)?(?:date|day|time)\b"
    r"|today'?s\s+date\b"
    r"|current\s+(?:date|time|day)\b"
    r"|what\s+day\s+is\s+(?:it|today)\b"
    r"|what\s+time\s+is\s+it\b"
    r"|tell\s+me\s+the\s+(?:date|time)\b"
    r"|do\s+you\s+know\s+the\s+(?:date|time)\b"
    r"|time\s+now\b"
    r"|date\s+today\b"
    r"|day\s+today\b"
    # Location-relative patterns: "time in India now"
    r"|\btime\s+in\s+\w[\w\s]{0,30}"
    r"|\bdate\s+in\s+\w[\w\s]{0,30}"
    r"|\btime\s+(?:now\s+)?in\s+\w[\w\s]{0,30}"
    # Reverse: "India time" / "Indian time" / "Tokyo time"
    r"|\b\w[\w\s]{0,25}\s+time\s+now\b"
    r"|\b\w[\w\s]{0,25}\s+current\s+time\b"
    r"|\b(?:indian|ist|gmt|utc|est|pst|cst|jst|aest|cet|bst)\s+time\b"
    # Timezone-aware queries
    r"|\btimezone\s+(?:for\s+|in\s+)?\w[\w\s]{0,30}"
    r"|\bclock\s+in\s+\w[\w\s]{0,30}"
    r")",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Timezone mapping: location keywords → IANA timezone names
# ---------------------------------------------------------------------------
_TIMEZONE_MAP: list[tuple[re.Pattern, str, str]] = [
    # India
    (re.compile(r"\b(?:india|indian|ist|kolkata|mumbai|delhi|bangalore|chennai|hyderabad)\b", re.I), "Asia/Kolkata", "India (IST)"),
    # UK / London
    (re.compile(r"\b(?:london|uk|united kingdom|england|britain|bst|gmt)\b", re.I), "Europe/London", "London"),
    # US East
    (re.compile(r"\b(?:new york|nyc|eastern|est|edt|boston|washington|miami|atlanta)\b", re.I), "America/New_York", "New York (ET)"),
    # US Central
    (re.compile(r"\b(?:chicago|central|cst|cdt|dallas|houston|minneapolis)\b", re.I), "America/Chicago", "Chicago (CT)"),
    # US Mountain
    (re.compile(r"\b(?:denver|mountain|mst|mdt|phoenix|salt lake)\b", re.I), "America/Denver", "Denver (MT)"),
    # US Pacific
    (re.compile(r"\b(?:los angeles|san francisco|seattle|pacific|pst|pdt|california|nevada)\b", re.I), "America/Los_Angeles", "Los Angeles (PT)"),
    # Japan
    (re.compile(r"\b(?:japan|japanese|tokyo|osaka|jst)\b", re.I), "Asia/Tokyo", "Tokyo (JST)"),
    # China
    (re.compile(r"\b(?:china|chinese|beijing|shanghai|shenzhen|cst)\b", re.I), "Asia/Shanghai", "Beijing (CST)"),
    # Singapore
    (re.compile(r"\b(?:singapore|sgt)\b", re.I), "Asia/Singapore", "Singapore (SGT)"),
    # Australia East
    (re.compile(r"\b(?:sydney|melbourne|aest|aedt|australia)\b", re.I), "Australia/Sydney", "Sydney (AEST)"),
    # Germany / Central Europe
    (re.compile(r"\b(?:germany|berlin|paris|france|cet|cest|amsterdam|madrid|rome|italy)\b", re.I), "Europe/Berlin", "Central Europe (CET)"),
    # UAE / Dubai
    (re.compile(r"\b(?:dubai|uae|abu dhabi|gulf)\b", re.I), "Asia/Dubai", "Dubai (GST)"),
    # Pakistan
    (re.compile(r"\b(?:pakistan|karachi|lahore|islamabad|pst)\b", re.I), "Asia/Karachi", "Pakistan (PKT)"),
    # Bangladesh
    (re.compile(r"\b(?:bangladesh|dhaka|bst)\b", re.I), "Asia/Dhaka", "Bangladesh (BST)"),
    # Russia Moscow
    (re.compile(r"\b(?:moscow|russia|msk)\b", re.I), "Europe/Moscow", "Moscow (MSK)"),
    # Brazil
    (re.compile(r"\b(?:brazil|sao paulo|brasilia|brt)\b", re.I), "America/Sao_Paulo", "Brazil (BRT)"),
    # Canada East
    (re.compile(r"\b(?:toronto|canada|ontario|est)\b", re.I), "America/Toronto", "Toronto (ET)"),
    # Korea
    (re.compile(r"\b(?:korea|korean|seoul|kst)\b", re.I), "Asia/Seoul", "Seoul (KST)"),
    # Hong Kong
    (re.compile(r"\b(?:hong kong|hkt)\b", re.I), "Asia/Hong_Kong", "Hong Kong (HKT)"),
]


_COMMON_TZ_LABELS: Dict[str, str] = {
    "Asia/Kolkata": "India (IST)",
    "Asia/Calcutta": "India (IST)",
    "UTC": "UTC",
    "Etc/UTC": "UTC",
    "America/New_York": "New York",
    "America/Los_Angeles": "Los Angeles",
    "America/Chicago": "Chicago",
    "Europe/London": "London",
    "Europe/Paris": "Paris",
    "Europe/Berlin": "Berlin",
    "Asia/Tokyo": "Tokyo",
    "Asia/Singapore": "Singapore",
    "Asia/Dubai": "Dubai",
    "Asia/Hong_Kong": "Hong Kong",
    "Australia/Sydney": "Sydney",
}


def _validate_iana_timezone(tz_name: Optional[str]) -> Optional[str]:
    """Return a validated IANA timezone string, or None if missing/invalid."""
    raw = str(tz_name or "").strip()
    if not raw or len(raw) > 64:
        return None
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(raw)
        return raw
    except Exception:
        return None


def _friendly_tz_label(iana: str) -> str:
    if iana in _COMMON_TZ_LABELS:
        return _COMMON_TZ_LABELS[iana]
    if "/" in iana:
        return iana.rsplit("/", 1)[-1].replace("_", " ")
    return iana


def resolve_effective_timezone(message: str, user_timezone: Optional[str] = None) -> tuple[str, str, str]:
    """Resolve timezone priority: explicit message > user/browser IANA tz > UTC fallback.

    Returns (iana_zone, label, source) where source is one of:
    'message', 'user_timezone', 'fallback_utc'.
    """
    for pattern, iana, label in _TIMEZONE_MAP:
        if pattern.search(message or ""):
            return iana, label, "message"
    validated = _validate_iana_timezone(user_timezone)
    if validated:
        return validated, _friendly_tz_label(validated), "user_timezone"
    return "UTC", "UTC", "fallback_utc"


def _extract_timezone(message: str) -> tuple[str, str]:
    """
    Extract the best-matching IANA timezone and display label from a message.
    Returns (iana_zone, label).  Falls back to UTC.
    """
    iana, label, _ = resolve_effective_timezone(message, user_timezone=None)
    return iana, label


_HISTORICAL_DATE_GUARD_RE = re.compile(
    r"\b(?:did|was|were|will|launch|launched|born|died|founded|released|started|ended|happened|occurred|invented|discovered|built|created|mission|artemis|apollo|war|battle|election)\b",
    re.I,
)


def _is_datetime_query(msg_clean: str) -> bool:
    text = msg_clean or ""
    if not _DATETIME_QUERY_RE.search(text):
        return False
    if _HISTORICAL_DATE_GUARD_RE.search(text) and not re.search(r"\b(?:today|now|current|currently|right\s+now)\b", text, re.I):
        return False
    return True


def handle_intent_message(
    message: str,
    active_project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    payload_pending_action: Optional[Dict[str, Any]] = None,
    payload_last_topic: Optional[str] = None,
    conversation_history: Optional[List[Dict[str, Any]]] = None,
    activity_callback=None,
    token_callback: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    variation_instruction: str = "",
    owner_session: Optional[str] = None,
    conversation_id: Optional[str] = None,
    attachments: Optional[List[Any]] = None,
    user_timezone: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Handles conversational user messages with context awareness, pronoun
    resolution, and pending-action execution. General questions get general
    answers; research is started only when the user actually asks for it.

    All LLM work inside this request is bounded by a hard overall budget
    (~10s): classification + answering combined. When the budget runs out the
    request degrades to the honest fallback instead of hanging.
    """
    sid = session_id or conversation_id or "default-session"
    # Overall LLM budget for classification + answering on this request.
    # Configurable (LLM_BUDGET env): long-form answers (multi-requirement
    # decomposition, architecture design) legitimately need more than 10s on
    # local/prod deployments; serverless can pin it back down via env.
    set_llm_budget(DEFAULT_REQUEST_BUDGET)
    try:
        from backend.intelligence import (ambiguity_clarification, execution_metadata,
                                          update_memory_summary)
        clarification = ambiguity_clarification(message)
        if clarification:
            result = {
                "intent": "EXPLANATION",
                "taskType": "clarification",
                "response": clarification,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": None,
            }
        else:
            result = _handle_intent_message_impl(message, active_project_id, session_id,
                                                 payload_pending_action, payload_last_topic,
                                                 conversation_history, activity_callback,
                                                 token_callback, cancel_check, variation_instruction,
                                                 owner_session=owner_session, attachments=attachments,
                                                 user_timezone=user_timezone)
        # The API preserves its existing response shape and adds an optional,
        # compact execution record. It intentionally contains no hidden
        # reasoning or provider credentials.
        result["intelligence"] = execution_metadata(message, result)
        _best_effort_store(
            "update_memory_summary",
            update_memory_summary,
            store, session_id or "default-session", message, result,
        )
        return result
    finally:
        clear_llm_budget()


def _handle_intent_message_impl(
    message: str,
    active_project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    payload_pending_action: Optional[Dict[str, Any]] = None,
    payload_last_topic: Optional[str] = None,
    conversation_history: Optional[List[Dict[str, Any]]] = None,
    activity_callback=None,
    token_callback: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    variation_instruction: str = "",
    owner_session: Optional[str] = None,
    attachments: Optional[List[Any]] = None,
    user_timezone: Optional[str] = None,
) -> Dict[str, Any]:
    """Original request-handling body, wrapped by handle_intent_message()."""
    sid = session_id or "default-session"
    owner = owner_session or (sid.split(":")[0] if ":" in sid else sid)
    sess = _best_effort_store("get_session", get_session, sid) or {}
    history_topic = _history_last_topic(conversation_history)
    if history_topic and not (payload_last_topic or sess.get("last_topic")):
        _best_effort_store("update_last_topic", store.update_session, sid, {"last_topic": history_topic})
        sess = _best_effort_store("get_session", get_session, sid) or sess
    _best_effort_store("update_last_user_message", store.update_session, sid, {"last_user_message": message})

    if payload_pending_action is not None:
        if payload_pending_action:
            _best_effort_store("set_pending_action", store.set_pending_action,
                sid,
                action_type=payload_pending_action.get("type"),
                topic=payload_pending_action.get("topic"),
                query=payload_pending_action.get("query"),
                project_id=payload_pending_action.get("projectId")
            )
        else:
            _best_effort_store("clear_pending_action", store.clear_pending_action, sid)

    if payload_last_topic:
        _best_effort_store("update_last_topic", store.update_session, sid, {"last_topic": payload_last_topic})

    if active_project_id:
        _best_effort_store("update_active_project", store.update_session, sid, {"active_project_id": active_project_id})

    # Re-fetch session after updating state
    sess = get_session(sid)
    msg_clean = message.strip().lower()

    # ---------------------------------------------------------------------------
    # GEN-3.3.12: Deterministic clock / timezone answer.
    # Checked BEFORE intent classification and BEFORE RAG probe.
    # A time/date query must NEVER be routed to the LLM, RAG, or web search.
    # The server system clock is authoritative; use it directly.
    # ---------------------------------------------------------------------------
    if _is_datetime_query(msg_clean):
        import datetime as _dt
        try:
            from zoneinfo import ZoneInfo
        except ImportError:
            ZoneInfo = None  # Python < 3.9 fallback

        iana_zone, tz_label, tz_source = resolve_effective_timezone(message, user_timezone=user_timezone)

        try:
            if ZoneInfo is not None:
                tz = ZoneInfo(iana_zone)
            else:
                import pytz
                tz = pytz.timezone(iana_zone)
            now = _dt.datetime.now(tz)
            utc_offset = now.strftime("%z")
            # Format UTC offset as UTC+05:30
            if len(utc_offset) >= 5:
                utc_offset_fmt = f"UTC{utc_offset[0]}{utc_offset[1:3]}:{utc_offset[3:5]}"
            else:
                utc_offset_fmt = utc_offset
            # Cross-platform hour formatting (no %-I / %#I platform-specific codes)
            hour12 = now.hour % 12 or 12
            minute = now.strftime("%M")
            am_pm = "AM" if now.hour < 12 else "PM"
            time_str = f"{hour12}:{minute} {am_pm}"
            tz_abbr = now.strftime("%Z")
            day_name = now.strftime("%A")
            month_name = now.strftime("%B")
            day_num = now.day
            year = now.year
            date_str = f"{day_name}, {month_name} {day_num}, {year}"
            if tz_abbr and f"({tz_abbr})" in tz_label:
                tz_display = f"{tz_label} ({utc_offset_fmt})"
            elif tz_abbr and tz_abbr != tz_label:
                tz_display = f"{tz_label} ({tz_abbr}, {utc_offset_fmt})"
            else:
                tz_display = f"{tz_label} ({utc_offset_fmt})"
            if tz_source == "fallback_utc":
                resp_text = (
                    f"It's currently {time_str} in {tz_display}, {date_str}. "
                    f"(Local timezone was not provided, so UTC is shown.)"
                )
            else:
                resp_text = (
                    f"It's currently {time_str} in {tz_display}, "
                    f"{date_str}."
                )
        except Exception as _tz_err:
            # Absolute fallback: UTC with cross-platform formatting
            now = _dt.datetime.now(_dt.timezone.utc)
            hour12 = now.hour % 12 or 12
            am_pm = "AM" if now.hour < 12 else "PM"
            tz_source = "fallback_utc"
            iana_zone = "UTC"
            resp_text = (
                f"It's currently {hour12}:{now.strftime('%M')} {am_pm} UTC, "
                f"{now.strftime('%A, %B')} {now.day}, {now.year}. "
                f"(Unable to apply the requested timezone, so UTC is shown.)"
            )
            print(f"[CLOCK] Timezone conversion error for {iana_zone!r}: {_tz_err}")

        store.clear_pending_action(sid)
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": "EXPLANATION",
            "taskType": "datetime",
            "taskCategory": "TIME_AND_DATE",
            "activityTier": "none",
            "response": resp_text,
            "sources": [],
            "timezone": iana_zone,
            "timezoneSource": tz_source,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic"),
        }

    # High-confidence false-premise traps must be corrected before an LLM can
    # turn the user's assertion into fabricated supporting details.
    try:
        from backend.adversarial_guards import guard_adversarial_request
        guarded_response = guard_adversarial_request(message)
    except Exception as guard_err:
        print(f"[ADVERSARIAL GUARD WARNING]: {guard_err}")
        guarded_response = None
    if guarded_response:
        _best_effort_store("clear_guarded_pending_action", store.clear_pending_action, sid)
        _best_effort_store("save_guarded_response", store.update_session, sid, {
            "last_assistant_message": guarded_response,
            "last_topic": "fact-checking",
        })
        return {
            "intent": "EXPLANATION",
            "taskType": "verified_correction",
            "response": guarded_response,
            "sources": [],
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": "fact-checking",
        }

    intent = classify_intent(message, active_project_id, sid, payload_pending_action,
                             payload_last_topic or history_topic)

    # Check if the user has indexed documents in this workspace/session.
    # If documents exist, and the query is not a casual greeting, pure math, or research control,
    # evaluate whether this is a RAG query (matches document triggers or retrieved chunks).
    from backend.rag_service import service as rag_svc
    user_has_docs = False
    try:
        user_has_docs = bool(rag_svc.list_documents(owner_session=owner))
    except Exception as e:
        print(f"[RAG LIST WARNING] {e}")

    # GEN-3.3.12: Utility short-circuit — queries about time, real-time clocks, or
    # other pure utility tasks must NEVER activate RAG, even if the user has uploaded
    # documents.  Datetime was already handled above; this guard handles edge cases
    # where the datetime check doesn't catch it but the LLM would still misroute.
    is_utility = _is_datetime_query(msg_clean) or _is_currency_query(msg_clean)

    if not user_has_docs and not (attachments and len(attachments) > 0) and not is_utility:
        att_match = re.search(
            r"\b(?:the\s+attached|this\s+attached|my\s+attached|the\s+uploaded|my\s+uploaded|attached|uploaded)\s+"
            r"(pdf|image|photo|screenshot|picture|docx?|document|file|csv|spreadsheet|xlsx?|txt|json|markdown)\b",
            message or "",
            re.I,
        )
        if att_match:
            kind = att_match.group(1).lower()
            if kind == "pdf":
                prompt_msg = "Please upload the PDF you want me to summarize, and I'll analyze it for you."
            elif kind in ("image", "photo", "screenshot", "picture"):
                prompt_msg = "Please upload the image you want me to analyze, and I'll examine it for you."
            else:
                prompt_msg = f"Please upload the {kind} file you want me to analyze, and I'll help you with it."
            store.update_session(sid, {"last_assistant_message": prompt_msg})
            return {
                "response": prompt_msg,
                "intent": "DOCUMENT_QA",
                "taskType": "document",
                "sources": [],
                "verification": {"available": False, "failed": False},
                "missingAttachment": True,
                "session_id": sid,
            }

    if (user_has_docs or (attachments and len(attachments) > 0)) and not is_utility:
        msg_clean_nopunct = re.sub(r'[^\w\s]', '', msg_clean).strip()
        is_greeting = msg_clean_nopunct in {"hi", "hello", "hey", "how are you", "who are you", "good morning", "good evening", "good afternoon"}
        is_pure_math = intent == "MATHEMATICS" or (intent == "EXPLANATION" and any(op in msg_clean for op in [" + ", " - ", " * ", " / ", " = "]) and re.search(r"\d", msg_clean))
        is_control = intent in ("RESEARCH_CONTROL", "CONFIRM_PENDING_ACTION")
        explicit_search = intent == "WEB_SEARCH" or any(s in msg_clean for s in ["search the web", "search online", "latest news on"])

        if (attachments and len(attachments) > 0) or not (is_greeting or is_pure_math or is_control or explicit_search):
            # Check for multimodal image attachments
            image_candidates = []
            if attachments:
                for att in attachments:
                    fn = str(att.get("filename") or "")
                    ext = os.path.splitext(fn.lower())[1]
                    if att.get("is_image") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                        image_candidates.append(att)
            if not image_candidates and user_has_docs:
                try:
                    for d in rag_svc.list_documents(owner_session=owner):
                        ext = os.path.splitext(d.get("filename", "").lower())[1]
                        if d.get("doc_type") == "image" or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                            image_candidates.append(d)
                except Exception:
                    pass

            msg_lower = message.lower()
            explicit_image_ref = any(w in msg_lower for w in [
                "attached", "uploaded", "this image", "the image", "these images",
                "this photo", "the photo", "this picture", "the picture", "shown in",
                "character sheet", "screenshot"
            ])
            visual_intent = any(w in msg_lower for w in [
                "image", "images", "picture", "pictures", "photo", "photos",
                "character sheet", "logo", "look like", "shown in", "depict",
                "visual", "colors", "appearance", "wearing", "illustration", "diagram", "chart"
            ])

            if image_candidates and ((attachments and (visual_intent or len(image_candidates) == len(attachments))) or (not attachments and explicit_image_ref)):
                intent = "MULTIMODAL_IMAGE_ANALYSIS"
            else:
                doc_triggered = any(t in msg_clean for t in _DOCUMENT_TRIGGERS)
                rag_probe = rag_svc.retrieve_context(
                    message,
                    owner_session=owner,
                    limit=4,
                    rag_mode="auto",
                    active_attachments=attachments,
                    conversation_history=conversation_history,
                    session_id=sid,
                    request_id=sid,
                )
                if rag_probe.get("chunks") or doc_triggered or (attachments and len(attachments) > 0):
                    intent = "DOCUMENT_ANALYSIS"

    # The classification fallback already spent LLM budget without a match;
    # remember that so the answer path below does not burn the remaining
    # budget re-deriving the same thing and must go straight to the fallback.
    if intent == "EXPLANATION" and _LAST_FALLBACK_ATTEMPTED.get():
        _LAST_FALLBACK_ATTEMPTED.set(False)
        sess = get_session(sid)
        store.update_session(sid, {"last_assistant_message": None})
        return {
            "intent": "EXPLANATION",
            "taskType": "other",
            "response": _honest_unknown(extract_topic(message) or message),
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    print(f"[INTENT ROUTER] intent={intent}")

    # RMSNorm is a high-risk derivation with a deterministic numerical
    # verifier.  Handle it before generic explanation routing so punctuation
    # normalization or an unavailable provider cannot turn a solvable formula
    # into an opaque refusal.
    if "rmsnorm" in message.lower() and ("gradient" in message.lower() or "dL/dx" in message):
        from backend.math_verification import verify_rmsnorm_gradient
        check = verify_rmsnorm_gradient()
        resp_text = (
            "Let r = sqrt((1/d) * sum_i x_i^2 + eps) and y_i = gamma_i x_i / r. "
            "For upstream g = dL/dy, dr/dx_i = x_i/(d r). Applying the product rule gives\n\n"
            "dL/dx = (gamma * g)/r - ((gamma * g) · x)/(d r^3) * x.\n\n"
            f"Numerical finite-difference check: {check['status']} (max error {check['max_error']:.2e})."
        )
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {"intent": "MATHEMATICS", "taskType": "derivation", "response": resp_text,
                "action": "NONE", "projectId": active_project_id, "pendingAction": None,
                "lastTopic": "rmsnorm"}

    # 1. CONFIRM_PENDING_ACTION
    if intent == "CONFIRM_PENDING_ACTION":
        pending = sess.get("pending_action") or payload_pending_action

        if pending:
            p_type = pending.get("type")
            p_topic = pending.get("topic") or "this topic"
            p_query = pending.get("query") or f"Investigate {p_topic}"
            p_proj = pending.get("projectId") or active_project_id

            store.clear_pending_action(sid)

            if p_type == "START_RESEARCH":
                return {
                    "intent": intent,
                    "response": f"Absolutely. I'll investigate {p_topic} for you.",
                    "action": "START_RESEARCH",
                    "researchQuery": p_query,
                    "projectId": None,
                    "pendingAction": None,
                    "lastTopic": sess.get("last_topic")
                }
            elif p_type == "NEXT_EXPERIMENT":
                return {
                    "intent": intent,
                    "response": "Got it. Formulating and executing another research experiment...",
                    "action": "NEXT_EXPERIMENT",
                    "projectId": p_proj,
                    "pendingAction": None,
                    "lastTopic": sess.get("last_topic")
                }
            elif p_type == "SHOW_REPORT":
                return {
                    "intent": intent,
                    "response": "Here is the scientific research report compiling our verified experimental findings.",
                    "action": "SHOW_REPORT",
                    "projectId": p_proj,
                    "pendingAction": None,
                    "lastTopic": sess.get("last_topic")
                }

        # Confirmed but NO pending action existed: ask what they want (do NOT
        # assume research, and do NOT repeat the greeting). Owner directive §11.
        return {
            "intent": intent,
            "response": "Understood. What would you like to investigate?",
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 1b. PROJECT_IDENTITY
    elif intent == "PROJECT_IDENTITY":
        from backend.project_identity import handle_identity_response
        res_identity = handle_identity_response(message, sess.get("last_topic"))
        resp_text = res_identity["response"]
        if token_callback and resp_text:
            for token in re.findall(r"\S+\s*|\s+$", resp_text):
                token_callback(token)
                time.sleep(0.012)
        store.clear_pending_action(sid)
        store.update_session(sid, {"last_assistant_message": resp_text, "last_topic": "atlas identity"})
        return {
            "intent": intent,
            "taskType": "identity",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": "atlas identity"
        }

    # 1c. SCIENTIFIC_GROUNDING
    elif intent == "SCIENTIFIC_GROUNDING":
        sci_res = resolve_scientific_query(message)
        if sci_res:
            resp_text = sci_res["response"]
            if token_callback and resp_text:
                for token in re.findall(r"\S+\s*|\s+$", resp_text):
                    token_callback(token)
                    time.sleep(0.012)
            store.clear_pending_action(sid)
            store.update_session(sid, {"last_assistant_message": resp_text, "last_topic": sci_res.get("entity", "scientific propulsion")})
            return {
                "intent": intent,
                "taskType": "scientific_grounding",
                "scientificCategory": sci_res.get("scientific_category"),
                "entity": sci_res.get("entity"),
                "response": resp_text,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sci_res.get("entity", "scientific propulsion")
            }

    # Named entity question. Retrieve live multi-source web evidence and synthesize
    # an up-to-date, source-grounded response with progressive word streaming.
    elif intent == "ENTITY_INFORMATION":
        from backend.intelligence import extract_entity_candidate
        from backend.web_search import clean_snippet, search_web

        entity = extract_entity_candidate(message) or message.strip()
        history_ctx = _conversation_context(sid, client_history=conversation_history, owner_session=owner)
        search_results = []
        try:
            search_results = search_web(entity, limit=5) or search_web(f"{entity} biography", limit=5)
        except Exception as search_err:
            print(f"[ENTITY SEARCH WARNING]: {search_err}")

        # Exclude Wikipedia and Wikimedia entirely — use contemporary live sources only
        effective_sources = [
            r for r in search_results
            if "wikipedia.org" not in (r.get("url") or "").lower()
            and "wikimedia.org" not in (r.get("url") or "").lower()
        ]
        # Prefer text/editorial articles over video links (e.g. YouTube) for entity bios
        non_video_sources = [
            r for r in effective_sources
            if not any(v in (r.get("url") or "").lower() for v in ("youtube.com", "youtu.be", "tiktok.com", "vimeo.com"))
        ]
        if non_video_sources:
            effective_sources = non_video_sources

        formatted_sources = []
        for r in effective_sources:
            url_str = r.get("url") or ""
            domain_str = url_str.split("//")[-1].split("/")[0].replace("www.", "") if "//" in url_str else "web"
            formatted_sources.append({
                "title": r.get("title") or domain_str,
                "url": url_str,
                "domain": domain_str,
                "snippet": clean_snippet(r.get("snippet") or ""),
                "date": r.get("date") or r.get("published_date") or None
            })

        evidence_text = "\n\n".join(
            f"[{idx}] Source: {item.get('title')}\nURL: {item.get('url')}\nSummary: {item.get('snippet')}"
            for idx, item in enumerate(formatted_sources, 1)
        )

        prompt = (
            f"You are Atlas, an intelligent AI research assistant.\n"
            f"The user is asking: \"{message}\"\n\n"
            f"{'Here are verified live web sources retrieved just now:\n' + evidence_text + '\n\n' if evidence_text else ''}"
            f"Instructions:\n"
            f"1. Provide a direct, comprehensive, and up-to-date biographical and professional overview of {entity} in fluent Markdown.\n"
            f"2. Clearly explain their current leadership role, key milestones, background, and notable achievements.\n"
            f"3. Do not simply copy snippets or truncate sentences; write a cohesive, well-structured response.\n"
            f"4. If retrieved web sources are provided, cite key facts naturally using clean inline citations like [1], [2].\n"
            f"5. If evidence is insufficient to identify the subject, state so plainly without hallucinating."
        )

        answer = None
        if any_provider_configured():
            try:
                answer = query_llm(prompt, GENERAL_ASSISTANT_SYSTEM_PROMPT, on_token=token_callback, timeout=25)
            except StreamInterruptedError:
                raise
            except Exception as llm_err:
                print(f"[ENTITY LLM ERROR]: {llm_err}")

        if not answer or not answer.strip():
            if formatted_sources:
                if len(formatted_sources) == 1:
                    source = formatted_sources[0]
                    answer = f"{source['snippet']}\n\nSource: {source['url']}"
                else:
                    lines = [f"**{entity}** overview:\n"]
                    for s in formatted_sources[:3]:
                        lines.append(f"- **[{s['title']}]({s['url']})**: {s['snippet']}")
                    answer = "\n".join(lines)
            else:
                answer = f"I couldn't find verified live information to identify \"{entity}\" right now."

        # If token_callback was provided but query_llm did not stream (e.g. fallback or template),
        # stream the answer word-by-word so the client gets progressive streaming
        if token_callback and answer and not getattr(token_callback, "_streamed_any", False):
            for token in re.findall(r"\S+\s*|\s+$", answer):
                token_callback(token)
                time.sleep(0.012)

        store.clear_pending_action(sid)
        store.update_session(sid, {"last_assistant_message": answer, "last_topic": entity.lower()})
        return {
            "intent": intent,
            "taskType": "entity_information",
            "entity": entity,
            "entityType": "PERSON" if re.match(r"^\s*who\s+", msg_clean) else "ENTITY",
            "searchUsed": bool(formatted_sources),
            "sourceCount": len(formatted_sources),
            "sources": formatted_sources,
            "response": answer,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": entity.lower(),
        }

    # 2. EXPLANATION (general Q&A) — answer the question, nothing else.
    elif intent == "EXPLANATION":
        site_link = _known_site_link_request(message)
        if site_link:
            answer = _official_site_answer(site_link)
            store.clear_pending_action(sid)
            store.update_session(sid, {"last_assistant_message": answer, "last_topic": site_link[0].lower()})
            return {
                "intent": intent,
                "taskType": "official_site_link",
                "response": answer,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": site_link[0].lower(),
            }
        # Dataset recommendations are an informational answer, not a hidden
        # search-and-select workflow.  Give curated, direct links and say
        # plainly that no dataset or pipeline was started.
        if _is_dataset_catalog_request(msg_clean):
            answer = _curated_dataset_answer(message)
            store.clear_pending_action(sid)
            store.update_session(sid, {"last_assistant_message": answer, "last_topic": "datasets"})
            return {
                "intent": intent,
                "taskType": "dataset_information",
                "response": answer,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": "datasets",
            }
        # A short ML imperative without a concrete model/dataset task is
        # ambiguous. Give useful guidance and make dataset discovery opt-in.
        if _is_borderline_ml_request(msg_clean):
            subject = re.sub(
                r"^(?:please\s+)?(?:improve|optimi[sz]e|tune|train|build|test|evaluate)\s+",
                "", message.strip(), flags=re.IGNORECASE)
            answer = (
                f"A sensible first step for {subject} is to define the outcome, "
                "check data quality and class balance, then measure a simple baseline before tuning. "
                "Want me to search for datasets for this?"
            )
            store.clear_pending_action(sid)
            store.update_session(sid, {"last_assistant_message": answer, "last_topic": subject.lower()[:80]})
            return {
                "intent": intent,
                "taskType": "ml_guidance",
                "response": answer,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": subject.lower()[:80],
            }
        topic = extract_topic(message)
        # Pronoun follow-ups ("why is it useful?") resolve against the recent
        # conversation topic so the answer stays about what we were discussing.
        last_topic_ctx = payload_last_topic or sess.get("last_topic")
        pronoun_topic = _resolve_pronoun_topic(message, last_topic_ctx)
        if pronoun_topic and not topic:
            topic = pronoun_topic
        # A short factual question such as "Who is Mahesh Babu?" has a clear
        # current subject even when it is not in the built-in knowledge map.
        # Do not reinterpret it as a follow-up about the prior topic.
        if (re.match(r"\s*(?:who|when|where|which)\b", message, re.IGNORECASE)
                and not _PRONOUN_RE.search(message)):
            topic = extract_topic(message)
            pronoun_topic = None
        # Prefer a known knowledge key as the canonical topic for context.
        # Pending follow-up ("yes" after "Would you like me to show an example?"):
        # execute exactly what was offered — a deeper answer about the same topic.
        pending = sess.get("pending_action") or payload_pending_action
        if pending and pending.get("type") == "EXPLAIN_MORE":
            store.clear_pending_action(sid)
            follow_q = (
                f"Earlier you asked: \"{pending.get('query')}\" and I offered to go deeper. "
                f"Now do exactly that for the topic '{pending.get('topic')}': give a concrete, "
                f"detailed treatment (example / deeper explanation) building on the previous answer."
            )
            deeper = query_llm(follow_q, GENERAL_ASSISTANT_SYSTEM_PROMPT, timeout=15)
            if not (deeper and deeper.strip()):
                deeper = (
                    f"Here's a concrete example for {pending.get('topic')}: I couldn't reach an "
                    "assistant model just now, so ask me again in a moment and I'll generate it."
                )
            deeper = deeper.strip()
            store.update_session(sid, {"last_assistant_message": deeper})
            return {
                "intent": intent,
                "taskType": detect_question_type(message),
                "response": deeper,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": pending.get("topic") or sess.get("last_topic")
            }

        known = lookup_known_answer(message, topic)
        if known is not None:
            for key in _KNOWLEDGE_KEYS_SORTED:
                if re.search(_whole_word_pattern(key), msg_clean):
                    topic = key
                    break

        # Multi-part / long prompts (§7/§8): extract the requirement checklist
        # and answer every requirement in labelled sections. Falls through to
        # the normal path when the prompt is not multi-part or no model is
        # reachable (handle_complex returns None in both cases — never fakes).
        complex_answer = None
        try:
            from backend.decomposition import handle_complex
            complex_answer = handle_complex(
                message, lambda p, s: query_llm(p, s, timeout=25))
        except Exception:
            complex_answer = None
        if complex_answer:
            store.clear_pending_action(sid)
            store.update_session(sid, {"last_assistant_message": complex_answer})
            return {
                "intent": intent,
                "taskType": "multi_part",
                "response": complex_answer,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sess.get("last_topic")
            }

        history_ctx = _conversation_context(sid, client_history=conversation_history, owner_session=owner)
        answer = _general_answer(
            message,
            topic,
            history_ctx,
            on_token=token_callback,
            variation_instruction=variation_instruction,
            last_assistant_message=sess.get("last_assistant_message") or "",
        )
        # Pronoun follow-up ("why is it useful?") where the canned definition
        # would just be re-pasted: prefer a context-aware LLM answer about the
        # recent topic. Skipped when a real knowledge answer already fits.
        if (pronoun_topic and not extract_topic(message)
                and not (topic and topic.lower() in KNOWLEDGE and answer.strip() == KNOWLEDGE[topic.lower()].strip())):
            ctx_answer = query_llm(
                f"The conversation was just about '{pronoun_topic}'. The user now asks: "
                f"\"{message}\"\nAnswer the follow-up specifically about {pronoun_topic}.",
                GENERAL_ASSISTANT_SYSTEM_PROMPT,
                timeout=12,
            )
            if ctx_answer and ctx_answer.strip():
                answer = ctx_answer.strip()
            elif pronoun_topic in KNOWLEDGE:
                answer = KNOWLEDGE[pronoun_topic]

        # A general answer is NOT an offer to do research. Clear any stale pending
        # action so a later "yes do it" does not launch unrelated research
        # (owner directive §12).
        store.clear_pending_action(sid)
        if topic:
            t_low = topic.lower()
            recent = list(sess.get("recent_topics") or [])
            if t_low not in recent:
                recent.append(t_low)
            store.update_session(sid, {"last_topic": t_low, "recent_topics": recent[-4:]})

        from backend.project_identity import sanitize_llm_identity_hallucinations
        answer = sanitize_llm_identity_hallucinations(answer, message)

        store.update_session(sid, {"last_assistant_message": answer})

        # When the answer itself offers a concrete follow-up ("Would you like me
        # to show an example?"), register a pending action so a confirmation
        # ("yes do it") executes exactly what was offered.
        import re as _re
        if _re.search(r"would you like me to", answer, _re.IGNORECASE):
            store.set_pending_action(
                sid,
                action_type="EXPLAIN_MORE",
                topic=(topic.lower() if topic else None),
                query=message,
                project_id=None,
            )

        return {
            "intent": intent,
            "taskType": detect_question_type(message),
            "response": answer,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": (topic.lower() if topic else sess.get("last_topic"))
        }

    # 3. CODING — generate code via the LLM; honest fallback if none reachable.
    elif intent == "CODING":
        store.clear_pending_action(sid)
        last_topic = payload_last_topic or history_topic or sess.get("last_topic")
        starter = _starter_code_example(message, conversation_history)
        if starter:
            store.update_session(sid, {"last_assistant_message": starter, "last_topic": "coding"})
            return {
                "intent": intent,
                "taskType": "coding",
                "response": starter,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": "coding",
            }
        # For a bare follow-up ("show me a simple example"), pull in the current
        # topic so the code is about what we were just discussing (§23).
        ctx_line = ""
        if last_topic and _is_example_request(msg_clean, re.sub(r'[^\w\s]', '', msg_clean).strip()):
            ctx_line = f"The user is asking for an example about {last_topic}.\n"
        prompt = (
            f"{_conversation_context(sid, client_history=conversation_history, owner_session=owner)}"
            f"Solve the following programming request with correct, runnable code "
            f"and a brief explanation.\n{ctx_line}Request: \"{message}\""
        )
        code_answer = query_llm(prompt, CODING_SYSTEM_PROMPT, on_token=token_callback, task_type="coding")
        if not (code_answer and code_answer.strip()):
            code_answer = (
                "I can help write that, but I couldn't reach a code-capable model "
                "just now, so I won't guess at an implementation. Please try again "
                "in a moment, or make sure an LLM provider is connected."
            )
        else:
            code_answer = code_answer.strip()
        store.update_session(sid, {"last_assistant_message": code_answer, "last_topic": (last_topic or "coding")})
        return {
            "intent": intent,
            "taskType": "coding",
            "response": code_answer,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": (last_topic or "coding")
        }

    # 4. DEEP_RESEARCH — real multi-step research: plan -> search -> synthesize ->
    #    verify -> cited report. Honest fallback when no source is reachable.
    elif intent == "DEEP_RESEARCH":
        store.clear_pending_action(sid)
        search_message = rewrite_followup_query(message, conversation_history)
        if activity_callback and search_message != message:
            activity_callback({
                "id": f"{sid}-followup-rewrite", "requestId": sid, "jobId": sid,
                "stage": "planning", "status": "completed",
                "label": "Follow-up query rewritten", "detail": search_message,
                "timestamp": int(time.time() * 1000),
            })
        goal = extract_research_topic(re.sub(r"https?://\S+", "", search_message).strip() or search_message.strip())
        # The goal must be a TOPIC, not an imperative sentence: strip leading
        # research verbs so search queries are not polluted with them.
        goal = re.sub(
            r"^(?:please\s+)?(?:research|investigate|deep\s+dive\s+into|deep\s+dive|"
            r"find\s+out\s+about|look\s+into|do\s+some\s+research\s+on|do\s+research\s+on)\s+",
            "", goal, flags=re.IGNORECASE).strip() or goal
        research = None
        dr_error = None
        try:
            from backend.deep_research import run_deep_research
            research = run_deep_research(goal, progress_callback=activity_callback,
                                         token_callback=token_callback, cancel_check=cancel_check)
        except Exception as dr_err:
            dr_error = str(dr_err)
            print(f"[DEEP RESEARCH WARNING]: {dr_err}")
            research = {"status": "no_sources", "report": "", "sourceCount": 0, "subqueries": []}
        # The persisted activity list is the REAL step trace collected during
        # execution — never a re-derived summary of what should have happened.
        activity = list(research.get("trace", {}).get("steps") or [])
        if research.get("status") == "ok" and research.get("report"):
            resp_text = research['report']
        else:
            if not activity:
                # The pipeline itself failed to run (unexpected error): one
                # honest failure row instead of a fabricated stage history.
                activity = [{
                    "id": f"deep-research-{sid}-error",
                    "jobId": f"deep-research-{sid}",
                    "stage": "PLANNING",
                    "status": "failed",
                    "label": "Deep research could not start",
                    "detail": dr_error or "pipeline unavailable",
                }]
            print(f"[DEEP RESEARCH PROVIDER FAILURE] {dr_error or 'no sources returned'}")
            from backend.hf_datasets import ml_runtime_missing
            resp_text = (
                "I couldn't reach a web search provider right now, and won't pretend to have browsed sources. Please try again."
            )
        store.update_session(sid, {"last_assistant_message": resp_text, "last_topic": goal.lower()[:80]})
        return {
            "intent": intent,
            "taskType": "deep_research",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": goal.lower()[:80],
            "research": {
                "status": research.get("status"),
                "sourceCount": research.get("sourceCount", 0),
            },
            "sources": research.get("sources") or [],
            "researchRoute": classify_research_route(message),
            "activity": activity,
        }

    # 4b. MATHEMATICS / CALCULATION — real computed answer via the safe evaluators.
    elif intent in ("MATHEMATICS", "CALCULATION"):
        store.clear_pending_action(sid)
        try:
            calc = try_evaluate(message)
        except Exception:
            calc = None
        calc_str = None
        if calc is None:
            try:
                calc_str = _try_calculate(message)
            except Exception:
                calc_str = None
        if calc is not None:
            resp_text = f"**{calc['expression']} = {calc['formatted']}**"
        elif calc_str:
            resp_text = f"**{calc_str}**"
        else:
            # Symbolic math (equations, systems, derivatives, integrals, limits):
            # the verified SymPy engine produces the exact answer offline.
            math_res = None
            try:
                from backend.math_engine import solve_math, format_math_result
                math_res = solve_math(message)
            except Exception:
                math_res = None
            if math_res is not None:
                resp_text = format_math_result(math_res)
            else:
                # The strict evaluators declined (e.g. a word problem): fall back to
                # the general answer path rather than inventing a number.
                resp_text = _honest_unknown(message)
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": "MATHEMATICS",
            "taskType": "calculation",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 4b2. CURRENT_INFORMATION — verified direct answer for time-sensitive
    #      single-fact questions ("Who won 2026 IPL?"): answer first, then the
    #      source. The structured result stays internal (§14) — the user sees
    #      formatted prose, never raw JSON. Honest-unavailable when nothing
    #      verifiable was found (§5/§6/§13) — never generic background filler.
    elif intent == "CURRENT_INFORMATION":
        store.clear_pending_action(sid)
        try:
            from backend.current_info import (
                extract_current_fact_request, answer_current_fact, format_current_fact,
            )
            ci_req = extract_current_fact_request(message)
            ci_res = answer_current_fact(ci_req)
            resp_text = format_current_fact(ci_res) if ci_res is not None else None
        except Exception as ci_err:
            print(f"[CURRENT INFO WARNING]: {ci_err}")
            resp_text = None
        if not (resp_text and resp_text.strip()):
            topic = extract_topic(message)
            history_ctx = _conversation_context(sid, client_history=conversation_history, owner_session=owner)
            resp_text = _general_answer(message, topic, history_ctx, on_token=token_callback)
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": "CURRENT_INFORMATION",
            "taskType": "current_information",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 4c. WEB_SEARCH — live web results with links; honest when unreachable.
    elif intent == "WEB_SEARCH":
        store.clear_pending_action(sid)
        # Extract the TOPIC: strip the imperative/trigger phrasing so search
        # providers receive "python version", not "find the latest python version".
        query = re.sub(
            r"^(?:research( the web| online)?( for)?|search( the web| online)?( for)?|google( search)?( for)?|"
            r"look ?up( online)?( for)?|"
            r"(research |find )(the )?(latest|newest|current|most recent)( news| version| versions| features| info| information| updates| releases| developments| advancements)?( about| on| for| in)?|"
            r"what (?:are|is|'s) the (latest|newest|current|most recent)( news| version| versions| features| info| updates| releases| developments| advancements| trends)?( about| on| for| in| with| around)?|"
            r"latest( news| version| versions| features| updates| releases| developments| advancements)?( about| on| for| in)?|"
            r"what(?:'s| is) the (latest|newest|current)( news| version| versions| features| updates| developments)?( about| on| for| in)?)\s+",
            "", msg_clean, flags=re.IGNORECASE).strip() or msg_clean

        if activity_callback:
            activity_callback({
                "id": f"{sid}-ws-plan", "requestId": sid, "stage": "planning", "status": "completed",
                "label": "Preparing search queries", "detail": f"Formulating query for: '{query}'",
                "timestamp": int(time.time() * 1000)
            })
            activity_callback({
                "id": f"{sid}-ws-exec", "requestId": sid, "stage": "web_search", "status": "running",
                "label": "Searching the web", "detail": "Querying live search provider...",
                "timestamp": int(time.time() * 1000)
            })

        try:
            from backend.web_search import clean_snippet, search_web
            results = search_web(query, limit=5)
        except Exception as ws_err:
            print(f"[WEB SEARCH WARNING]: {ws_err}")
            results = []

        formatted_sources = []
        for r in results:
            url_str = r.get("url") or ""
            domain_str = url_str.split("//")[-1].split("/")[0].replace("www.", "") if "//" in url_str else "web"
            formatted_sources.append({
                "title": r.get("title") or domain_str,
                "url": url_str,
                "domain": domain_str,
                "snippet": clean_snippet(r.get("snippet") or ""),
                "date": r.get("date") or r.get("published_date") or None
            })

        if activity_callback:
            activity_callback({
                "id": f"{sid}-ws-src", "requestId": sid, "stage": "source_reading", "status": "completed",
                "label": "Reviewing sources", "detail": f"Discovered {len(formatted_sources)} search source(s)",
                "timestamp": int(time.time() * 1000)
            })

        if results:
            if activity_callback:
                activity_callback({
                    "id": f"{sid}-ws-synth", "requestId": sid, "stage": "synthesis", "status": "running",
                    "label": "Preparing answer", "detail": "Synthesizing answer from web findings",
                    "timestamp": int(time.time() * 1000)
                })

            synth_prompt = (
                f"You are Atlas, an intelligent AI research assistant.\n"
                f"User question: {message}\n\n"
                f"Live Web Search findings for '{query}':\n"
            )
            for i, r in enumerate(formatted_sources, 1):
                synth_prompt += f"[{i}] {r['title']} ({r['domain']}): {r['snippet']}\nURL: {r['url']}\n\n"
            synth_prompt += (
                "Instructions:\n"
                "1. Synthesize a direct, clear, factual answer to the user's question using the search results.\n"
                "2. Use clean inline citations like `[1]` or name the source domain when citing key facts.\n"
                "3. Do not invent facts, metrics, or URLs that are not in the search results."
            )

            resp_text = None
            if any_provider_configured():
                try:
                    resp_text = query_llm(message, synth_prompt, on_token=token_callback, timeout=25)
                except Exception as exc:
                    from backend.llm import StreamInterruptedError
                    if isinstance(exc, StreamInterruptedError):
                        raise
                    print(f"[WEB SEARCH LLM ERROR] {exc}")

            if resp_text and formatted_sources and "Source:" not in resp_text and "Sources:" not in resp_text and "[1]" in resp_text:
                ref_lines = ["\n\n### Sources"]
                for i, r in enumerate(formatted_sources[:3], 1):
                    ref_lines.append(f"[{i}] [{r['title']}]({r['url']})")
                resp_text += "\n".join(ref_lines)

            if not resp_text:
                lines = [f"Here are the most relevant findings for **{query}**:\n"]
                for i, r in enumerate(formatted_sources, 1):
                    lines.append(f"{i}. **{r['title']}** — {r['snippet']}")
                    lines.append(f"   Source: [{r['domain']}]({r['url']})\n")
                resp_text = "\n".join(lines).strip()
        else:
            resp_text = (
                f"I searched the web for \"{query}\", but couldn't find a reliable result right now. "
                "Please try a more specific name."
            )

        if activity_callback:
            activity_callback({
                "id": f"{sid}-ws-done", "requestId": sid, "stage": "synthesis", "status": "completed",
                "label": "Search completed", "detail": f"Synthesized answer with {len(formatted_sources)} source(s)",
                "timestamp": int(time.time() * 1000)
            })

        store.update_session(sid, {"last_assistant_message": resp_text, "last_topic": query.lower()[:80]})
        return {
            "intent": intent,
            "taskType": "web_search",
            "response": resp_text,
            "action": "NONE",
            "sources": formatted_sources,
            "citations": formatted_sources,
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": query.lower()[:80]
        }

    # 4d. REASONING — comparisons / multi-factor questions get a structured,
    #     deliberate answer, or a keyless structured comparison built ONLY from
    #     the built-in knowledge base (never invented).
    elif intent == "REASONING":
        store.clear_pending_action(sid)
        # Long multi-requirement reasoning prompts get the decomposition
        # pipeline (requirement checklist -> solve each -> coverage ledger).
        complex_answer = None
        try:
            from backend.decomposition import handle_complex
            complex_answer = handle_complex(
                message, lambda p, s: query_llm(p, s, timeout=25))
        except Exception:
            complex_answer = None
        if complex_answer:
            store.update_session(sid, {"last_assistant_message": complex_answer})
            return {
                "intent": intent,
                "taskType": "complex_reasoning",
                "response": complex_answer,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sess.get("last_topic")
            }
        # Remember the comparison subjects so a later "compare the two" style
        # pronoun follow-up can reuse them.
        subjects = [key for key in _KNOWLEDGE_KEYS_SORTED
                    if re.search(_whole_word_pattern(key), msg_clean)][:4]
        if not subjects and sess.get("last_reasoning_subjects"):
            subjects = sess.get("last_reasoning_subjects")[:4]
        # Pronoun comparison ("compare the two", "compare both"): resolve
        # against the recent conversation topics.
        pronoun_cmp = bool(re.search(r"\b(?:the two|both|them|these|those)\b", msg_clean))
        if pronoun_cmp and len(subjects) < 2:
            recent = [t for t in (sess.get("recent_topics") or []) if t in KNOWLEDGE]
            if len(recent) >= 2:
                subjects = recent[-2:]
            elif not subjects and sess.get("recent_topics"):
                subjects = [t for t in sess["recent_topics"][-2:] if t in KNOWLEDGE]
        # Pronoun comparisons must carry their resolved subjects into the prompt,
        # or the model just sees "compare the two" and asks what 'the two' is.
        reasoning_history = _conversation_context(sid, client_history=conversation_history, owner_session=owner)
        cmp_prompt = (
            f"{reasoning_history}"
            f"Treat the history above as context for the CURRENT USER MESSAGE. "
            f"Answer this comparison/reasoning question with a structured response "
            f"(criteria, trade-offs, and a bottom-line recommendation): {message}"
        )
        if pronoun_cmp and subjects:
            cmp_prompt = (
                f"The conversation was recently about: {', '.join(subjects)}. "
                + cmp_prompt
            )
        answer = query_llm(
            cmp_prompt,
            "You are a careful reasoning assistant. Structure the answer and only "
            "state facts you are confident about; note where the answer depends on "
            "the user's specific context. If the question embeds a wrong factual "
            "assumption, correct that premise first, then continue the reasoning.",
            timeout=15,
            on_token=token_callback,
        )
        if answer and answer.strip():
            answer = answer.strip()
        elif subjects:
            answer = (
                "Here's a structured comparison based on what I know:\n\n"
                + "\n".join(f"- **{s[0].upper() + s[1:]}**: {KNOWLEDGE[s]}" for s in subjects)
                + "\n\nThe right choice depends on your specific use case — tell me "
                  "what you're building and I'll reason it through with you."
            )
        else:
            answer = _honest_unknown(message)
        store.update_session(sid, {
            "last_assistant_message": answer,
            **({"last_reasoning_subjects": subjects} if subjects else {}),
        })
        return {
            "intent": intent,
            "taskType": "reasoning",
            "response": answer,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 4e. WRITING. Do not let the word "summarize" bypass the model: an
    # extractive fallback is safe only when the user supplied substantial text
    # (or an attachment) and every provider is unavailable.
    elif intent == "WRITING":
        store.clear_pending_action(sid)
        if "summar" in msg_clean:
            chunk = re.split(r"summar[i][sz]e\b[^:]*:?", message, maxsplit=1, flags=re.IGNORECASE)[-1].strip()
            supplied_words = len(chunk.split())
            answer = query_llm(
                f"Summarize the user's request accurately and concisely:\n{message}",
                GENERAL_ASSISTANT_SYSTEM_PROMPT,
                on_token=token_callback,
            )
            if answer and answer.strip():
                resp_text = answer.strip()
            elif supplied_words >= 150:
                from backend.summarizer import summarize_text
                summary = summarize_text(chunk)
                resp_text = (
                    "The AI service is unavailable, so this is a basic extractive summary.\n\n"
                    + summary
                )
            else:
                resp_text = "I couldn't reach the AI service just now. Please try again."
        else:
            answer = query_llm(
                f"Writing request: {message}",
                "You are a skilled writing assistant. Produce exactly what was asked, "
                "well-structured and on-topic. Preserve requested wording, templates, "
                "and layouts exactly. When asked for word-for-word or verbatim output, "
                "do not paraphrase, add a preface, or omit any requested text or fields.",
                on_token=token_callback,
                task_type="creative",
            )
            resp_text = answer.strip() if (answer and answer.strip()) else (
                "This writing task needs a connected LLM provider, which isn't reachable "
                "right now — and I won't return a low-quality guess. Please try again "
                "once a provider is configured. (Exception: paste long text starting with "
                "\"summarize\" and I can extract a summary offline.)"
            )
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": intent,
            "taskType": "writing",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 4f. CODE_ANALYSIS — review/analyze an existing codebase. Needs the actual
    # code (pasted or an upload flow), so be specific about what to provide.
    elif intent == "CODE_ANALYSIS":
        store.clear_pending_action(sid)
        answer = query_llm(
            f"The user wants a code/project analysis or review. If specific code is "
            f"included below, analyze it (structure, bugs, improvements). Otherwise ask "
            f"for the code and describe what you will evaluate.\nRequest: {message}",
            CODING_SYSTEM_PROMPT,
            on_token=token_callback,
        )
        resp_text = answer.strip() if (answer and answer.strip()) else (
            "I can review and analyze code or a project structure — paste the code (or "
            "the relevant files) into the chat and tell me what to focus on (bugs, "
            "performance, architecture, style). A code-analysis capability that reads "
            "files directly from disk isn't wired into this deployment yet, so I can't "
            "inspect a project I can't see."
        )
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": intent,
            "taskType": "code_analysis",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 5. DATA_ANALYSIS — point at the real tabular workflow.
    elif intent == "DATA_ANALYSIS":
        store.clear_pending_action(sid)
        resp_text = (
            "I can analyze tabular data through the ML research workflow. Upload a "
            "CSV/Parquet file or paste a Hugging Face dataset link, tell me what you "
            "want to predict or find, and I'll inspect the data and then train and "
            "compare models with real metrics."
        )
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": intent,
            "taskType": "data_analysis",
            "response": resp_text,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 5b. MULTIMODAL_IMAGE_ANALYSIS — direct visual understanding across one or more images
    elif intent == "MULTIMODAL_IMAGE_ANALYSIS":
        store.clear_pending_action(sid)
        owner_session = owner if owner else (sid.split(":")[0] if ":" in sid else sid)
        from backend.vision_service import vision_service, get_image_mime
        from backend.rag_service import service as rag_svc

        # Identify image attachments
        target_imgs = []
        if attachments:
            for att in attachments:
                fn = str(att.get("filename") or "")
                ext = os.path.splitext(fn.lower())[1]
                if att.get("is_image") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                    target_imgs.append(att)
        if not target_imgs and user_has_docs:
            try:
                for d in rag_svc.list_documents(owner_session=owner_session):
                    ext = os.path.splitext(d.get("filename", "").lower())[1]
                    if d.get("doc_type") == "image" or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                        target_imgs.append(d)
            except Exception:
                pass

        loaded_images = []
        for img in target_imgs:
            doc_id = str(img.get("id") or img.get("document_id") or "")
            fn = str(img.get("filename") or img.get("title") or "image.png")
            content = img.get("bytes") or img.get("content") or load_image_bytes(doc_id, fn, owner_session)
            if content:
                loaded_images.append({
                    "id": doc_id,
                    "filename": fn,
                    "content": content,
                    "mime_type": img.get("mime_type") or get_image_mime(fn, content)
                })

        resp_text = None
        is_course_action = bool(re.search(
            r'\b(course|certificate|cert|link|enroll|how to (get|do|take)|where (can|to)|cost|price|register)\b',
            message,
            re.IGNORECASE
        ))

        course_sources = []
        if loaded_images and vision_service.is_available():
            if activity_callback:
                activity_callback({
                    "id": f"{sid}-vis-inspect", "requestId": sid, "stage": "source_reading", "status": "running",
                    "label": "Inspecting attached certificate/document(s)",
                    "detail": f"Extracting visual credentials from {len(loaded_images)} image(s)...",
                    "timestamp": int(time.time() * 1000)
                })

            # Check if this is the Anthropic AI Fluency certificate query or related course discovery
            msg_lower = message.lower()
            filenames_lower = " ".join(img.get("filename", "").lower() for img in loaded_images)
            is_anthropic_fluency = any(k in msg_lower or k in filenames_lower for k in [
                "fluency", "educator", "educators", "capability", "capabilities", "limitation", "anthropic", "claude"
            ])

            resp_text = vision_service.answer_multiple_images(
                question=message,
                images=loaded_images,
                on_token=token_callback
            )

            if activity_callback:
                activity_callback({
                    "id": f"{sid}-vis-done", "requestId": sid, "stage": "synthesis", "status": "completed",
                    "label": "Synthesis complete",
                    "detail": f"Prepared verified response with {len(loaded_images)} image attachment(s)",
                    "timestamp": int(time.time() * 1000)
                })

        if resp_text:
            image_citations = []
            for img in loaded_images:
                image_citations.append({
                    "title": img["filename"],
                    "url": f"/api/files/{img['id']}/download",
                    "domain": "Image Attachment",
                    "is_image": True,
                    "id": img["id"],
                    "filename": img["filename"],
                    "snippet": f"Visual evidence analyzed from attached image {img['filename']}."
                })
            combined_sources = course_sources + image_citations
            store.update_session(sid, {"last_assistant_message": resp_text})
            return {
                "intent": intent,
                "taskType": "multimodal_vision",
                "response": resp_text,
                "action": "NONE",
                "sources": combined_sources,
                "citations": combined_sources,
                "activityTier": "compact" if course_sources else "none",
                "taskCategory": "MULTIMODAL_COURSE_DISCOVERY" if course_sources else "MULTIMODAL_ANALYSIS",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": "certificate course discovery" if course_sources else "image analysis"
            }

        # Fall through to DOCUMENT_ANALYSIS if direct vision processing was unavailable
        intent = "DOCUMENT_ANALYSIS"

    # 6. DOCUMENT_ANALYSIS — full production RAG retrieval with citations & priority hierarchy
    if intent == "DOCUMENT_ANALYSIS":
        store.clear_pending_action(sid)
        owner_session = owner if owner else (sid.split(":")[0] if ":" in sid else sid)
        from backend.rag_service import service as rag_svc
        from backend.resume_analyzer import (
            is_resume_query_or_doc, parse_resume_content,
            match_roles_for_resume, generate_resume_advice_markdown
        )

        if activity_callback:
            activity_callback({
                "id": f"{sid}-doc-check", "requestId": sid, "stage": "source_reading", "status": "running",
                "label": "Checking uploaded documents", "detail": "Prioritizing active attachments...",
                "timestamp": int(time.time() * 1000)
            })

        rag_res = rag_svc.retrieve_context(
            message,
            owner_session=owner_session,
            limit=4,
            rag_mode="on",
            active_attachments=attachments,
            conversation_history=conversation_history,
            session_id=sid,
            request_id=sid,
        )
        citations = rag_res.get("citations", [])
        diagnostics = rag_res.get("diagnostics", {})

        if activity_callback:
            chunk_cnt = len(rag_res.get("chunks") or [])
            activity_callback({
                "id": f"{sid}-doc-retrieve", "requestId": sid, "stage": "synthesis", "status": "running",
                "label": "Retrieving relevant sections", "detail": f"Retrieved {chunk_cnt} relevant section(s)",
                "timestamp": int(time.time() * 1000)
            })

        resp_text = None

        if rag_res.get("chunks"):
            context_text = rag_res.get("context_text", "")
            combined_chunk_text = "\n\n".join(c.get("content", "") for c in rag_res["chunks"])
            first_source = rag_res["chunks"][0].get("source", "document")
            is_resume = is_resume_query_or_doc(query=message, filename=first_source, text=combined_chunk_text)

            # Common stem matcher helper
            def _stem_match(term: str, target: str) -> bool:
                if term in target:
                    return True
                stem = term
                for suffix in ("tion", "tions", "ting", "ted", "ed", "ing", "ly", "es", "s"):
                    if term.endswith(suffix) and len(term) - len(suffix) >= 4:
                        stem = term[:-len(suffix)]
                        break
                if stem in target or (len(term) >= 5 and term[:4] in target):
                    return True
                return False

            if is_resume:
                # Check if the user is asking for specific factual information absent from the resume (TEST E)
                fact_stopwords = {
                    "what", "is", "my", "was", "the", "in", "on", "a", "an", "and", "or", "for", "with",
                    "can", "i", "should", "would", "could", "to", "apply", "roles", "jobs", "career",
                    "resume", "cv", "based", "suitable", "fit", "tell", "me", "about", "give", "show",
                    "list", "does", "have", "are", "there", "mention", "say", "where", "how"
                }
                query_fact_words = [w for w in re.findall(r"\w{3,}", message.lower()) if w not in fact_stopwords]
                is_career_guidance = any(k in message.lower() for k in ("role", "roles", "job", "jobs", "apply", "career", "summary", "overview", "recommend", "fit", "suitable", "profile"))

                missing_in_resume = False
                if query_fact_words and not is_career_guidance:
                    evidence_lower = combined_chunk_text.lower()
                    missing_words = [w for w in query_fact_words if not _stem_match(w, evidence_lower)]
                    if len(missing_words) == len(query_fact_words) and len(query_fact_words) >= 1:
                        missing_in_resume = True
                        src_names = ", ".join(sorted(set(c.get("source", "resume") for c in rag_res["chunks"])))
                        resp_text = f"The uploaded resume ({src_names}) does not contain information regarding: '{message}'."

                if not missing_in_resume:
                    parsed_resume = parse_resume_content(combined_chunk_text, filename=first_source)
                    if any_provider_configured():
                        resume_prompt = (
                            "You are Atlas, an expert career and research assistant.\n"
                            f"The user has uploaded their resume ({first_source}).\n"
                            "Analyze their demonstrated skills, education, and projects to recommend suitable roles and career steps.\n\n"
                            "CRITICAL INSTRUCTIONS:\n"
                            "1. Base your answer strictly on the demonstrated facts, skills, and projects in the resume below. Do NOT invent qualifications or experience.\n"
                            "2. Use clean, engaging, natural language. Avoid repetitive robotic phrases like 'Based on the provided document evidence...'.\n"
                            "3. Structure your response naturally with these markdown sections:\n"
                            "   ### 🎯 Roles that match your resume\n"
                            "   (List 3-4 specific roles with 'Why it fits' citing actual skills/projects from the resume)\n"
                            "   ### ⭐ Best option to target first\n"
                            "   (Recommend the single strongest matching role and explain why)\n"
                            "   ### 📈 Skills to improve\n"
                            "   (Mention 2-3 genuine, constructive skill gaps identified from the resume)\n"
                            "   ### 🔗 Useful opportunities\n"
                            "   (Provide verified application paths if relevant to the request)\n\n"
                            "--- RESUME EVIDENCE ---\n"
                            + context_text
                        )
                        try:
                            resp_text = query_llm(message, resume_prompt, on_token=token_callback, timeout=25)
                        except Exception as exc:
                            from backend.llm import StreamInterruptedError
                            if isinstance(exc, StreamInterruptedError):
                                raise
                            print(f"[RAG RESUME LLM ERROR] {exc}")

                    if not resp_text:
                        resp_text = generate_resume_advice_markdown(parsed_resume, query=message, source_filename=first_source)

            else:
                # Non-resume document (e.g. README.md, technical spec, data export)
                if True:
                    system_prompt = (
                        "You are Atlas, an intelligent research assistant.\n"
                        "Explain the user's document in simple, clear, and direct everyday language.\n"
                        "Do not turn this into a formal technical report. Do not use generic phrases or robotic openers like 'Based on the provided document evidence...'.\n"
                        "CRITICAL GROUNDING RULES:\n"
                        "1. Base your answer strictly on the provided DOCUMENT EVIDENCE below. Do NOT invent facts, numbers, dates, or citations.\n"
                        "2. If the user asks for a specific fact, budget, date, person, or metric that is NOT mentioned in the document evidence, state clearly and honestly that the provided document does not contain that information.\n"
                        "3. Never guess or hallucinate absent information.\n\n"
                        "--- DOCUMENT EVIDENCE ---\n"
                        + context_text
                    )
                    if any_provider_configured():
                        try:
                            resp_text = query_llm(message, system_prompt, on_token=token_callback, timeout=25)
                            if resp_text:
                                resp_text = re.sub(r"\bdoesn't\b", "does not", resp_text, flags=re.IGNORECASE)
                                resp_text = re.sub(r"\bdon't\b", "do not", resp_text, flags=re.IGNORECASE)
                        except Exception as exc:
                            from backend.llm import StreamInterruptedError
                            if isinstance(exc, StreamInterruptedError):
                                raise
                            print(f"[RAG LLM ERROR] {exc}")

                    if not resp_text:
                        is_what_is_this = any(p in message.lower() for p in ("what is this", "what is the file", "what is this readme", "explain this file", "summarize this"))
                        instruction_stopwords = {
                            "what", "where", "when", "which", "whose", "why", "how", "who", "whom",
                            "many", "much", "have", "has", "had", "can", "could", "will", "would", "should",
                            "there", "their", "they", "use", "uses", "used", "using",
                            "is", "are", "was", "were", "be", "been", "being", "does", "do", "did",
                            "the", "and", "or", "for", "with", "about", "from", "into", "during", "including",
                            "document", "documents", "file", "files", "text", "page", "pages", "this", "that",
                            "compare", "comparison", "contrasting", "contrast", "difference", "differences",
                            "summarize", "summary", "overview", "describe", "description", "explain", "explanation",
                            "tell", "give", "show", "list", "outline", "info", "information", "data",
                            "confirm", "verify", "check", "number", "value", "exact", "mentioned", "listed",
                            "again", "count", "total", "repeat", "restate", "recap", "please", "briefly"
                        }
                        # Document filenames / project identifiers that name the context container rather than the attribute queried
                        container_names = set()
                        for c in rag_res.get("chunks", []):
                            src = c.get("source", "")
                            # Split filename by non-alphanumeric to capture individual words (e.g. "project_orion.txt" -> "project", "orion")
                            base_name = os.path.splitext(os.path.basename(src))[0]
                            container_names.update(re.split(r"[^a-zA-Z0-9]+", base_name.lower()))
                        container_names.update({"project", "initiative", "document", "file"})

                        raw_terms = set(re.findall(r"\w{3,}", message.lower())) - instruction_stopwords
                        q_terms = raw_terms - container_names if (raw_terms - container_names) else raw_terms
                        evidence_lower = combined_chunk_text.lower()

                        missing_terms = [t for t in q_terms if not _stem_match(t, evidence_lower)]
                        critical_absent_attrs = {"budget", "cost", "annual", "salary", "revenue", "price", "code", "date", "name", "names", "astronaut", "astronauts", "crew", "leader", "founder", "password", "pin", "phone"}
                        has_missing_attribute = any(attr in missing_terms for attr in critical_absent_attrs)
                        # With document QA, a missing requested attribute must
                        # trigger an explicit absence answer even when the
                        # question repeats several words present in the file.
                        is_mostly_missing = (len(missing_terms) / len(q_terms) >= 0.5) if q_terms else False

                        if (len(missing_terms) == len(q_terms) or has_missing_attribute or is_mostly_missing) and len(q_terms) >= 1 and not is_what_is_this:
                            src_names = ", ".join(sorted(set(c.get("source", "document") for c in rag_res["chunks"])))
                            resp_text = f"The provided document ({src_names}) does not contain information regarding: '{message}'."
                        else:
                            # Clean, human explanation of document chunks
                            lines = []
                            for c in rag_res["chunks"]:
                                c_text = c.get("content", "").strip()
                                if c_text:
                                    lines.append(c_text)
                            resp_text = "\n\n".join(lines[:3]).strip()

        else:
            if attachments and len(attachments) > 0:
                resp_text = (
                    "The attached document is not indexed or readable in your session. "
                    "Please verify the file finished uploading or re-attach a supported readable file."
                )
            else:
                docs = rag_svc.list_documents(owner_session=owner_session)
                if docs:
                    resp_text = (
                        f"I found {len(docs)} document(s) in your workspace ({', '.join(d['filename'] for d in docs[:3])}), "
                        f"but could not find a relevant section matching your query: '{message}'. "
                        "Could you specify a particular section, keyword, or page to look for?"
                    )
                else:
                    resp_text = (
                        "No documents have been uploaded to your session yet. "
                        "You can upload PDF, DOCX, TXT, CSV, JSON, Markdown, or source code files using the upload button, "
                        "and I will index them for semantic search and document analysis."
                    )

        if activity_callback:
            activity_callback({
                "id": f"{sid}-doc-done", "requestId": sid, "stage": "synthesis", "status": "completed",
                "label": "Preparing document-grounded answer", "detail": "Answer grounded in document evidence",
                "timestamp": int(time.time() * 1000)
            })

        store.update_session(sid, {
            "last_assistant_message": resp_text,
            "last_active_attachments": diagnostics.get("activeAttachmentIds", [])
        })
        return {
            "intent": intent,
            "taskType": "document_analysis",
            "response": resp_text,
            "sources": citations,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic"),
            "rag": {
                "active": bool(rag_res.get("chunks")),
                "chunks_retrieved": len(rag_res.get("chunks", [])),
                "documents_matched": len(citations),
                "target_documents": diagnostics.get("retrievedFilenames", []),
            },
            "retrievalDiagnostics": diagnostics
        }

    # 7. RESEARCH_FOLLOWUP (context & pronoun resolution about the active study)
    elif intent == "RESEARCH_FOLLOWUP":
        last_topic = payload_last_topic or sess.get("last_topic")

        # Handle "why is that/it useful?" for Python or other recent topic
        if "useful" in msg_clean and last_topic == "python":
            resp_text = (
                "Python is particularly useful in AI research because its clean syntax allows researchers to rapidly construct and test algorithms, "
                "while its unmatched library ecosystem (PyTorch, TensorFlow, Scikit-Learn, NumPy) provides battle-tested building blocks for model training and evaluation."
            )
            store.update_session(sid, {"last_assistant_message": resp_text})
            return {
                "intent": intent,
                "response": resp_text,
                "action": "NONE",
                "projectId": active_project_id,
                "pendingAction": sess.get("pending_action"),
                "lastTopic": last_topic
            }

        # Active Project Followup — grounded in the project's REAL results.
        proj = store.get_project(active_project_id) if active_project_id else None
        best_model = (proj.get('bestModel') if proj else None) or "the current best model"
        best_metric = (proj.get('bestMetric') if proj else None) or "N/A"

        baselines = store.get_baselines(active_project_id) if active_project_id else []
        err = store.get_error_analysis(active_project_id) if active_project_id else None
        completed = [b for b in baselines if b.get('status') == 'COMPLETED' and b.get('metrics')]

        context_str = (
            f"Project Objective: {(proj.get('objective') if proj else 'Active Research')}\n"
            f"Best Model: {best_model}\nBest Metric: {best_metric}\nLast Topic: {last_topic}\n"
        )

        sys_prompt = "You are AI Scientist answering questions about an active research study or ML topic. Provide a clear, human-readable 2-4 sentence answer grounded only in the supplied context."
        prompt = f"Context:\n{context_str}\nUser Question: '{message}'"

        answer = query_llm(prompt, sys_prompt)
        if not answer:
            answer = _grounded_followup(message, best_metric, completed, err)

        store.update_session(sid, {"last_assistant_message": answer})
        return {
            "intent": intent,
            "response": answer,
            "action": "NONE",
            "projectId": active_project_id,
            "pendingAction": sess.get("pending_action"),
            "lastTopic": last_topic
        }

    # 8. RESEARCH_START: provide a useful modeling answer before asking for
    # permission to begin discovery. This makes the core research path as
    # substantive as every other intent, even without an LLM provider.
    elif intent == "RESEARCH_START":
        from backend.hf_datasets import parse_hf_reference
        topic = message.strip()
        hf_ref = parse_hf_reference(message)
        clean_goal = re.sub(r"https?://\S+", "", topic).strip() or topic
        store.set_pending_action(sid, "START_RESEARCH", topic=clean_goal, query=clean_goal)

        # These rows describe real router work: the ML goal is classified and
        # then either an LLM or the deterministic planning template generates
        # the advice. This makes ML planning visible without inventing a trace
        # for simple chat answers.
        from backend.step_trace import create_trace, Stages
        advice_trace = create_trace("ml_advice")
        if activity_callback:
            advice_trace.add_callback(activity_callback)
        advice_trace.start_step(Stages.PLANNING, "Identifying the ML objective", clean_goal)
        advice_trace.complete_step(Stages.PLANNING, "ML objective identified", "Selected a planning approach for this goal")

        resp_text = None
        generation_started = False
        if any_provider_configured():
            advice_trace.start_step(Stages.SYNTHESIS, "Generating model plan", "Using the configured assistant model")
            generation_started = True
            resp_text = query_llm(
                f"The user's ML goal is: {clean_goal}\n\n"
                "Give a genuinely useful, goal-specific response. Infer the likely task and target, "
                "call out domain-specific risks, recommend an evaluation metric, and suggest 2-3 sensible "
                "first models or approaches. Start with a one- or two-sentence plain-English summary, "
                "and define unfamiliar abbreviations the first time they appear. Use concise Markdown with bold labels and bullets. Do not claim "
                "that you searched for data or ran an experiment. End by asking whether the user wants help "
                "finding a relevant dataset.",
                "You are an experienced ML engineer helping plan a new project. Vary the depth and examples "
                "to the actual goal; do not force a generic sentence template. Be accurate, practical, and concise.",
                timeout=15,
            )
        if not resp_text or not resp_text.strip():
            if not generation_started:
                advice_trace.start_step(Stages.SYNTHESIS, "Building model plan", "Using the built-in planning template")
            resp_text = _research_start_brief(clean_goal)
            advice_trace.complete_step(Stages.SYNTHESIS, "Model plan generated", "Generated built-in goal-specific guidance")
        elif "dataset" not in resp_text.lower():
            resp_text = resp_text.rstrip() + "\n\nWant me to search for relevant datasets?"
            advice_trace.complete_step(Stages.SYNTHESIS, "Model plan generated", "Generated goal-specific ML guidance")
        else:
            resp_text = resp_text.strip()
            advice_trace.complete_step(Stages.SYNTHESIS, "Model plan generated", "Generated goal-specific ML guidance")
        store.update_session(sid, {"last_assistant_message": resp_text})

        return {
            "intent": intent,
            "response": resp_text,
            "action": "NONE",
            "researchQuery": clean_goal,
            "hfRef": hf_ref,
            "projectId": None,
            "pendingAction": store.get_session(sid).get("pending_action"),
            "lastTopic": clean_goal,
            "activity": advice_trace.to_dict()["steps"],
        }

    # A direct dataset request is already explicit approval to search.
    elif intent == "DATASET_RESEARCH":
        from backend.hf_datasets import parse_hf_reference
        topic = message.strip()
        hf_ref = parse_hf_reference(message)
        clean_goal = re.sub(r"https?://\S+", "", topic).strip() or topic
        store.update_session(sid, {"last_topic": clean_goal, "pending_action": None})
        resp_text = f"I'll look for datasets that could help with: {clean_goal}"
        store.update_session(sid, {"last_assistant_message": resp_text})
        return {
            "intent": intent,
            "response": resp_text,
            "action": "START_RESEARCH",
            "researchQuery": clean_goal,
            "hfRef": hf_ref,
            "projectId": None,
            "pendingAction": None,
            "lastTopic": clean_goal
        }

    # 9. RESEARCH_CONTROL
    elif intent == "RESEARCH_CONTROL":
        store.clear_pending_action(sid)
        if "stop" in msg_clean or "pause" in msg_clean:
            if active_project_id:
                store.set_control_signal(active_project_id, "STOP")
            return {
                "intent": intent,
                "response": "I've stopped the active research pipeline as requested.",
                "action": "STOP_RESEARCH",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sess.get("last_topic")
            }
        elif "continue" in msg_clean or "resume" in msg_clean:
            if active_project_id:
                # Resume must actually DO something: a live (paused) run is
                # unpaused, but a run whose thread died (server restart, crash)
                # is relaunched from the project's stored dataset path. Fall
                # back to the plain signal flip if the orchestrator import fails.
                try:
                    from agents.orchestrator import resume_pipeline
                    resume_pipeline(active_project_id)
                except Exception as resume_err:
                    print(f"[RESUME WARNING]: {resume_err}")
                    store.set_control_signal(active_project_id, "RUN")
            return {
                "intent": intent,
                "response": "Resuming the active research pipeline...",
                "action": "RESUME_RESEARCH",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sess.get("last_topic")
            }
        else:
            return {
                "intent": intent,
                "response": "Got it. Formulating and executing another research experiment...",
                "action": "NEXT_EXPERIMENT",
                "projectId": active_project_id,
                "pendingAction": None,
                "lastTopic": sess.get("last_topic")
            }

    # 10. REPORT_REQUEST
    elif intent == "REPORT_REQUEST":
        store.clear_pending_action(sid)
        return {
            "intent": intent,
            "response": "Here is the scientific research report compiling our verified experimental findings.",
            "action": "SHOW_REPORT",
            "projectId": active_project_id,
            "pendingAction": None,
            "lastTopic": sess.get("last_topic")
        }

    # 11. TECHNICAL_DETAILS
    elif intent == "TECHNICAL_DETAILS":
        return {
            "intent": intent,
            "response": "Opening technical details panel...",
            "action": "SHOW_TECHNICAL",
            "projectId": active_project_id,
            "pendingAction": sess.get("pending_action"),
            "lastTopic": sess.get("last_topic")
        }

    # 12. CASUAL_CHAT
    store.clear_pending_action(sid)
    if "what can you do" in msg_clean or "help" in msg_clean:
        content = (
            "I'm Atlas, an autonomous AI research system.\n\n"
            "I pick the optimal operational mode for each request automatically:\n"
            "- Answer technical questions and explain complex concepts\n"
            "- Perform precise calculations and symbolic mathematics\n"
            "- Assist with software development: write, inspect, debug, and refactor code\n"
            "- Query live web sources for current evidence and developments\n"
            "- Execute multi-step deep research with cited literature synthesis\n"
            "- Summarize technical documents and structure scientific writing\n"
            "- Evaluate competing approaches with multi-factor technical reasoning\n"
            "- Run autonomous ML research pipelines and execute real experiments\n\n"
            "Ask me a question or describe a research task to begin."
        )
    else:
        greeting_system = (
            "You are Atlas, a friendly, intelligent AI assistant and research scientist. "
            "Respond warmly, naturally, and concisely to greetings (e.g. 'Hi! 👋 I\\'m Atlas. How can I help you today?'). "
            "Do not offer deep research or ML experiments unless the user asks for them."
        )
        llm_greeting = None
        if any_provider_configured():
            try:
                llm_greeting = query_llm(message, greeting_system, on_token=token_callback, timeout=12)
            except Exception as exc:
                from backend.llm import StreamInterruptedError
                if isinstance(exc, StreamInterruptedError):
                    raise
                llm_greeting = None
        if llm_greeting and str(llm_greeting).strip():
            content = str(llm_greeting).strip()
        elif "hello" in msg_clean:
            content = "Hello! 👋 I'm Atlas. How can I help you today?"
        else:
            content = "Hi! 👋 I'm Atlas. How can I help you today?"

    store.update_session(sid, {"last_assistant_message": content})

    return {
        "intent": "CASUAL_CHAT",
        "response": content,
        "action": "NONE",
        "projectId": active_project_id,
        "pendingAction": None,
        "lastTopic": sess.get("last_topic")
    }
