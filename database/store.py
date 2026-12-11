import os
import time
import json
import threading
import tempfile
from typing import Dict, Any, List, Optional

# Ensure a local .env is loaded so DATABASE_URL is visible in dev too. On Vercel
# the value is a real environment variable and this is a no-op.
try:
    import backend.config  # noqa: F401
except Exception:
    pass


def get_default_store_path():
    local_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "database")
    try:
        os.makedirs(local_dir, exist_ok=True)
        test_file = os.path.join(local_dir, ".writable_test")
        with open(test_file, "w") as f:
            f.write("test")
        os.remove(test_file)
        return os.path.join(local_dir, "research_store.json")
    except Exception:
        tmp_dir = os.path.join(tempfile.gettempdir(), "automl_scientist")
        os.makedirs(tmp_dir, exist_ok=True)
        return os.path.join(tmp_dir, "research_store.json")

STORE_FILE = get_default_store_path()

# When False, DATABASE_URL is ignored and the JSON file is used even if present
# (used by the hermetic unit-test suite and for local offline development).
DB_DISABLED = os.environ.get("STORE_DB_DISABLED", "").strip() in ("1", "true", "True")


def _llm_keys_configured() -> bool:
    """True when at least one LLM provider API key is present in the environment."""
    try:
        from backend.llm import any_provider_configured
        return any_provider_configured()
    except Exception:
        return False


class ResearchStore:
    """Facade over the persistent data layer.

    Two backends, chosen once at construction:

      * Postgres repository (default when DATABASE_URL is set and not disabled).
        Source of truth: PostgreSQL with a typed relational schema + pgvector.
      * JSON file (fallback, and always used when DATABASE_URL is unset).
        Legacy path, kept so the app degrades gracefully — offline dev, hermetic
        tests, and outages never crash a request.

    The public method set is unchanged from the original file-backed store, so
    backend routes, the orchestrator and tests keep working unchanged.
    """

    def __init__(self, filepath: str = STORE_FILE):
        self.filepath = filepath
        # RLock: public mutators hold the lock while mutating AND saving; save()
        # re-acquires it (reentrant) instead of deadlocking.
        self.lock = threading.RLock()
        self._init_db_error = None
        self._last_db_retry = 0.0
        self.repo = self._make_repo()
        self.backend = self.repo  # legacy attribute: tests may disable this
        self._db_healthy = self.repo is not None
        self._load()

    def _make_repo(self):
        is_deployed = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
        if DB_DISABLED:
            if is_deployed:
                raise RuntimeError("File-backed storage is disabled in deployed environments.")
            return None
        url = (os.environ.get("DATABASE_URL") or "").strip()
        if not url:
            if is_deployed:
                raise RuntimeError("DATABASE_URL is required in deployed environments.")
            return None
        try:
            from database.repository import Repository
            repo = Repository(url)
            repo.ensure_schema()
            repo.ensure_system_user()
            return repo
        except Exception as e:
            code = getattr(e, "sqlstate", None) or getattr(e, "pgcode", None) or "n/a"
            reason = str(e).splitlines()[0][:240]
            self._init_db_error = f"{type(e).__name__}: {reason}"
            print(f"[STORE DB INIT ERROR] type={type(e).__name__} code={code}")
            if is_deployed:
                raise RuntimeError("Configured database is unavailable; refusing unsafe local fallback.") from None
            return None

    # --------------------------------------------------------------- loading
    def _load(self):
        if self.repo is not None:
            try:
                self.repo.reconcile_stale_runs()
            except Exception as e:
                print(f"[STORE DB RECONCILE WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        self._load_file()

    def _load_file(self):
        """Load the JSON file into self.data (warm cache + fallback path)."""
        try:
            os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
            if os.path.exists(self.filepath):
                with open(self.filepath, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            else:
                self.data = self._default_state()
        except Exception:
            self.data = self._default_state()

    def _default_state(self) -> Dict[str, Any]:
        return {
            "projects": {},
            "datasets": {},
            "baselines": {},
            "experiments": {},
            "tree_nodes": {},
            "error_analyses": {},
            "literature": {},
            "reports": {},
            "sessions": {},
            "settings": {
                "llmProvider": "Not configured",
                "apiKeySet": False,
                "sandboxMode": "Process Sandbox (Subprocess isolation)",
                "dockerAvailable": False,
                "maxExperiments": 5,
                "timeBudgetMins": 60
            }
        }

    # --------------------------------------------------------------- writing
    def save(self, namespace: Optional[str] = None, key: Optional[str] = None):
        """Persist state. Postgres writes happen inside each mutator (one row /
        one upsert); with the file backend — or after a DB failure degraded to
        the file — this atomically rewrites the JSON."""
        with self.lock:
            if self.repo is None or not self._db_healthy:
                self._save_file()

    def _save_file(self):
        with self.lock:
            try:
                dir_name = os.path.dirname(self.filepath) or "."
                os.makedirs(dir_name, exist_ok=True)
                fd, tmp_path = tempfile.mkstemp(prefix=".research_store_", suffix=".tmp", dir=dir_name)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump(self.data, f, indent=2)
                    os.replace(tmp_path, self.filepath)
                except BaseException:
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                    raise
            except Exception as e:
                print(f"[STORE SAVE WARNING] error_type={type(e).__name__}")

    # -------------------------------------------------------------- settings
    def get_settings(self) -> Dict[str, Any]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_all_settings()
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("settings", {})

    def update_settings(self, settings: Dict[str, Any]):
        with self.lock:
            self.data.setdefault("settings", {}).update(settings)
            if self.repo is not None and self._db_healthy:
                try:
                    self.repo.set_settings(settings)
                except Exception as e:
                    print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                    self._db_healthy = False
            self.save()

    # -------------------------------------------------------------- projects
    def create_project(self, project_id: str, name: str, objective: str, dataset_name: str, budget: int, provider: str,
                       max_experiments: int = 5, dataset_path: Optional[str] = None, test_path: Optional[str] = None,
                       dataset_meta: Optional[Dict[str, Any]] = None,
                       owner_id: Optional[str] = None) -> Dict[str, Any]:
        import datetime
        project = {
            "id": project_id,
            "ownerId": owner_id,
            "name": name or objective[:40],
            "objective": objective,
            "researchQuestion": None,
            "datasetName": dataset_name or "Not selected",
            # Persisted launch context so an interrupted run can be relaunched
            # (resume) after a server restart without re-uploading the dataset.
            "datasetPath": dataset_path,
            "testPath": test_path,
            "datasetMeta": dataset_meta,
            "status": "QUEUED",
            "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "experimentsCount": 0,
            "maxExperiments": max_experiments,
            "bestMetric": "N/A",
            "bestModel": "Not trained",
            "llmProvider": provider or "HEURISTIC FALLBACK",
            # Bug 5: engineState must reflect the engine that will ACTUALLY run
            # (query_llm auto-races any provider with a key), not just the label
            # passed in — the old check showed "HEURISTIC FALLBACK" while the
            # pipeline silently used a configured LLM (and vice versa).
            "engineState": "LLM AUTONOMOUS" if _llm_keys_configured() else "HEURISTIC FALLBACK",
            "budgetMins": budget,
            "computeUsed": f"0.0 mins / {budget} mins",
            "activeAgent": "INITIALIZING",
            "agentLogs": [],
            "events": [],
            "controlSignal": "RUN", # "RUN", "PAUSE", "STOP"
            "stageStates": {
                "research_question": "NOT_STARTED",
                "dataset_eda": "NOT_STARTED",
                "literature_search": "NOT_STARTED",
                "baseline_training": "NOT_STARTED",
                "hypothesis_generation": "NOT_STARTED",
                "sandboxed_execution": "NOT_STARTED",
                "error_diagnostics": "NOT_STARTED",
                "research_report": "NOT_STARTED"
            }
        }
        with self.lock:
            self.data.setdefault("projects", {})[project_id] = project
            self._db_write(
                lambda: self.repo.save_project(
                    project_id, project,
                    user_id=self.repo.get_or_create_user(owner_id) if owner_id else None,
                ),
                file_fallback=lambda: self.save("projects", project_id))
        return project

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                project = self.repo.get_project(project_id)
                if project is not None:
                    with self.lock:
                        self.data.setdefault("projects", {})[project_id] = project
                    return project
                return None
            except Exception as e:
                print(f"[STORE DB WARNING] operation=get_project error_type={type(e).__name__}")
                self._db_healthy = False
                if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
                    raise RuntimeError("Project storage is unavailable.") from None
        return self.data.get("projects", {}).get(project_id)

    def list_projects(self, owner_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if not owner_id:
            return []
        if self.repo is not None and self._db_healthy:
            try:
                db_user_id = self.repo.get_user_id_by_external(owner_id)
                if db_user_id is None:
                    return []
                projects = self.repo.list_projects(user_id=db_user_id)
                with self.lock:
                    proj_map = self.data.setdefault("projects", {})
                    for p in projects:
                        proj_map[p["id"]] = p
                return projects
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
                if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
                    raise RuntimeError("Project storage is unavailable.") from None
        projects = list(self.data.get("projects", {}).values())
        return [project for project in projects if project.get("ownerId") == owner_id]

    def project_owned_by(self, project_id: str, owner_id: str) -> bool:
        if not project_id or not owner_id:
            return False
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.project_owned_by(project_id, owner_id)
            except Exception:
                self._db_healthy = False
                if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
                    raise RuntimeError("Project storage is unavailable.") from None
        project = self.data.get("projects", {}).get(project_id)
        return bool(project and project.get("ownerId") == owner_id)

    def update_project(self, project_id: str, updates: Dict[str, Any]):
        with self.lock:
            if self.repo is not None and self._db_healthy:
                # PATCH in Postgres without requiring the local cache.
                self._db_write(
                    lambda: self.repo.save_project(project_id, updates),
                    file_fallback=lambda: self._update_project_file(project_id, updates))
                # Keep the warm cache coherent for fallback reads.
                cached = self.data.get("projects", {}).get(project_id)
                if cached is not None:
                    cached.update(updates)
                return
            self._update_project_file(project_id, updates)
            self.save("projects", project_id)

    def _update_project_file(self, project_id: str, updates: Dict[str, Any]):
        if project_id in self.data.get("projects", {}):
            self.data["projects"][project_id].update(updates)

    def update_stage_state(self, project_id: str, stage: str, state: str):
        """Updates a specific stage state in the run state machine (NOT_STARTED, RUNNING, COMPLETED, FAILED, NOT_CONFIGURED)."""
        with self.lock:
            if self.repo is not None and self._db_healthy:
                def _db():
                    current = (self.repo.get_project(project_id) or {}).get("stageStates") or {}
                    current[stage] = state
                    self.repo.save_project(project_id, {"stageStates": current})
                self._db_write(_db,
                               file_fallback=lambda: self._update_stage_state_file(project_id, stage, state))
                cached = self.data.get("projects", {}).get(project_id)
                if cached is not None:
                    cached.setdefault("stageStates", {})[stage] = state
                return
            self._update_stage_state_file(project_id, stage, state)
            self.save("projects", project_id)

    def _update_stage_state_file(self, project_id: str, stage: str, state: str):
        if project_id in self.data.get("projects", {}):
            proj = self.data["projects"][project_id]
            proj.setdefault("stageStates", {})[stage] = state

    def add_event(self, project_id: str, event_type: str, details: Optional[Dict[str, Any]] = None):
        """Emits a structured backend event."""
        with self.lock:
            if self.repo is not None and self._db_healthy:
                self._db_write(
                    lambda: self.repo.append_project_event(project_id, event_type, details),
                    file_fallback=lambda: self._add_event_file(project_id, event_type, details))
                cached = self.data.get("projects", {}).get(project_id)
                if cached is not None:
                    import datetime
                    cached.setdefault("events", []).append({
                        "type": event_type,
                        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "details": details or {}
                    })
                return
            self._add_event_file(project_id, event_type, details)
            self.save("projects", project_id)

    def _add_event_file(self, project_id: str, event_type: str, details: Optional[Dict[str, Any]]):
        import datetime
        if project_id in self.data.get("projects", {}):
            evt = {
                "type": event_type,
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "details": details or {}
            }
            self.data["projects"][project_id].setdefault("events", []).append(evt)

    def set_control_signal(self, project_id: str, signal: str):
        updates: Dict[str, Any] = {"controlSignal": signal}
        if signal == "STOP":
            updates["status"] = "STOPPED"
        elif signal == "PAUSE":
            updates["status"] = "PAUSED"
        elif signal == "RUN":
            current = self.get_project(project_id) or {}
            if current.get("status") in ("PAUSED", "STOPPED"):
                updates["status"] = "IN_PROGRESS"
        self.update_project(project_id, updates)

    def add_agent_log(self, project_id: str, agent_name: str, message: str, status: str = "IN_PROGRESS"):
        with self.lock:
            if self.repo is not None and self._db_healthy:
                self._db_write(
                    lambda: self.repo.append_agent_log(project_id, agent_name, message, status),
                    file_fallback=lambda: self._add_agent_log_file(project_id, agent_name, message, status))
                cached = self.data.get("projects", {}).get(project_id)
                if cached is not None:
                    import datetime
                    cached["activeAgent"] = agent_name
                    cached.setdefault("agentLogs", []).append({
                        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "agent": agent_name,
                        "message": message,
                        "status": status
                    })
                return
            self._add_agent_log_file(project_id, agent_name, message, status)
            self.save("projects", project_id)

    def _add_agent_log_file(self, project_id: str, agent_name: str, message: str, status: str):
        import datetime
        if project_id in self.data.get("projects", {}):
            proj = self.data["projects"][project_id]
            proj["activeAgent"] = agent_name
            proj.setdefault("agentLogs", []).append({
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "agent": agent_name,
                "message": message,
                "status": status
            })

    # ----------------------------------------------------- per-project payloads
    def save_dataset_report(self, project_id: str, report: Dict[str, Any]):
        with self.lock:
            self.data.setdefault("datasets", {})[project_id] = report
            self._db_write(
                lambda: self.repo.save_dataset_report(project_id, report),
                file_fallback=lambda: self.save("datasets", project_id))

    def get_dataset_report(self, project_id: str) -> Optional[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_dataset_report(project_id)
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("datasets", {}).get(project_id)

    def save_baselines(self, project_id: str, baselines: List[Dict[str, Any]]):
        with self.lock:
            self.data.setdefault("baselines", {})[project_id] = baselines
            self._db_write(
                lambda: self.repo.save_baselines(project_id, baselines),
                file_fallback=lambda: self.save("baselines", project_id))

    def get_baselines(self, project_id: str) -> List[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_baselines(project_id)
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("baselines", {}).get(project_id, [])

    def save_tree_nodes(self, project_id: str, nodes: List[Dict[str, Any]]):
        with self.lock:
            self.data.setdefault("tree_nodes", {})[project_id] = nodes
            self._db_write(
                lambda: self.repo.save_tree_nodes(project_id, nodes),
                file_fallback=lambda: self.save("tree_nodes", project_id))

    def get_tree_nodes(self, project_id: str) -> List[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_tree_nodes(project_id)
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("tree_nodes", {}).get(project_id, [])

    def save_error_analysis(self, project_id: str, analysis: Dict[str, Any]):
        with self.lock:
            self.data.setdefault("error_analyses", {})[project_id] = analysis
            self._db_write(
                lambda: self.repo.save_error_analysis(project_id, analysis),
                file_fallback=lambda: self.save("error_analyses", project_id))

    def get_error_analysis(self, project_id: str) -> Optional[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_error_analysis(project_id)
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("error_analyses", {}).get(project_id)

    def save_literature(self, project_id: str, papers: List[Dict[str, Any]]):
        with self.lock:
            self.data.setdefault("literature", {})[project_id] = papers
            self._db_write(
                lambda: self.repo.save_literature(project_id, papers),
                file_fallback=lambda: self.save("literature", project_id))

    def get_literature(self, project_id: str) -> List[Dict[str, Any]]:
        if self.repo is not None and self._db_healthy:
            try:
                return self.repo.get_literature(project_id)
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("literature", {}).get(project_id, [])

    def save_report(self, project_id: str, report_md: str):
        with self.lock:
            self.data.setdefault("reports", {})[project_id] = report_md
            self._db_write(
                lambda: self.repo.save_report(project_id, report_md),
                file_fallback=lambda: self.save("reports", project_id))

    def get_report(self, project_id: str) -> Optional[str]:
        if self.repo is not None and self._db_healthy:
            try:
                report = self.repo.get_report(project_id)
                if report is not None:
                    with self.lock:
                        self.data.setdefault("reports", {})[project_id] = report
                    return report
                return None
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        return self.data.get("reports", {}).get(project_id)

    # ------------------------------------------------------------- sessions
    def get_session(self, session_id: str) -> Dict[str, Any]:
        sid = session_id or "default-session"
        if self.repo is not None and self._db_healthy:
            try:
                session = self.repo.get_session(sid)
                with self.lock:
                    self.data.setdefault("sessions", {})[sid] = session
                return session
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        with self.lock:
            sessions = self.data.setdefault("sessions", {})
            if sid not in sessions:
                sessions[sid] = {
                    "session_id": sid,
                    "last_user_message": None,
                    "last_assistant_message": None,
                    "last_topic": None,
                    "pending_action": None,
                    "active_project_id": None,
                    "messages": []
                }
                self.save("sessions", sid)
            return sessions[sid]

    def update_session(self, session_id: str, updates: Dict[str, Any]):
        sid = session_id or "default-session"
        with self.lock:
            if self.repo is not None and self._db_healthy:
                self._db_write(
                    lambda: self.repo.update_session(sid, updates),
                    file_fallback=lambda: self._update_session_file(sid, updates))
                cached = self.data.setdefault("sessions", {}).get(sid)
                if cached is not None:
                    cached.update(updates)
                return
            self._update_session_file(sid, updates)
            self.save("sessions", sid)

    def _update_session_file(self, session_id: str, updates: Dict[str, Any]):
        sessions = self.data.setdefault("sessions", {})
        if session_id not in sessions:
            sessions[session_id] = {
                "session_id": session_id,
                "last_user_message": None,
                "last_assistant_message": None,
                "last_topic": None,
                "pending_action": None,
                "active_project_id": None,
                "messages": []
            }
        sessions[session_id].update(updates)

    def set_pending_action(self, session_id: str, action_type: str, topic: Optional[str] = None, query: Optional[str] = None, project_id: Optional[str] = None):
        self.update_session(session_id, {
            "pending_action": {
                "type": action_type,
                "topic": topic,
                "query": query,
                "projectId": project_id
            }
        })

    def clear_pending_action(self, session_id: str):
        self.update_session(session_id or "default-session", {"pending_action": None})

    def record_message(self, session_id: str, role: str, content: str,
                       intent: Optional[str] = None, topic: Optional[str] = None,
                       research_id: Optional[str] = None,
                       pending_action: Optional[Dict[str, Any]] = None,
                       activity: Optional[List[Dict[str, Any]]] = None,
                       confidence: Optional[Dict[str, Any]] = None,
                       max_history: int = 200,
                       message_id: Optional[str] = None,
                       attachments: Optional[List[Dict[str, Any]]] = None):
        """Append a single conversational message to the session history.

        Stored as its own row (id, role, content, timestamp, intent, topic,
        research_id, pending_action) so the full conversation can be
        reconstructed and audited.
        """
        import datetime
        import uuid
        sid = session_id or "default-session"
        msg = {
            "id": message_id or str(uuid.uuid4()),
            "conversation_id": sid,
            "role": role,
            "content": content,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "intent": intent,
            "topic": topic,
            "research_id": research_id,
            "pending_action": pending_action,
            "activity": activity or [],
            "confidence": confidence,
            "attachments": attachments or [],
        }
        with self.lock:
            if self.repo is not None and self._db_healthy:
                repo_kwargs = {
                    "intent": intent, "topic": topic,
                    "research_id": research_id, "pending_action": pending_action,
                    "message_id": msg["id"],
                }
                # Preserve compatibility with existing repository adapters in
                # tests/older deployments; only traces need the new metadata.
                if activity:
                    repo_kwargs["activity"] = activity
                if confidence:
                    repo_kwargs["confidence"] = confidence
                self._db_write(
                    lambda: self.repo.record_message(sid, role, content, **repo_kwargs),
                    file_fallback=lambda: self._record_message_file(msg, max_history))
                cached = self.data.setdefault("sessions", {}).get(sid)
                if cached is not None:
                    history = cached.setdefault("messages", [])
                    history.append(msg)
                    if len(history) > max_history:
                        del history[:len(history) - max_history]
                return
            self._record_message_file(msg, max_history)
            self.save("sessions", sid)

    def _record_message_file(self, msg: Dict[str, Any], max_history: int):
        sid = msg["conversation_id"]
        sess = self.get_session(sid)
        history = sess.setdefault("messages", [])
        history.append(msg)
        if len(history) > max_history:
            del history[:len(history) - max_history]

    def get_messages(self, session_id: str) -> List[Dict[str, Any]]:
        sid = session_id or "default-session"
        if self.repo is not None and self._db_healthy:
            try:
                messages = self.repo.get_messages(sid)
                with self.lock:
                    cached = self.data.setdefault("sessions", {}).setdefault(sid, {"messages": []})
                    cached["messages"] = messages
                return messages
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        sess = self.get_session(sid)
        return sess.get("messages", [])

    def get_conversation_messages_for_owner(self, conversation_id: str, owner_id: str) -> List[Dict[str, Any]]:
        """Return messages for a conversation only if owned by `owner_id` (fail closed)."""
        clean_owner = str(owner_id or "").strip()
        clean_conv = str(conversation_id or "").strip()
        if not clean_owner or not clean_conv:
            return []
        full_sid = f"{clean_owner}:{clean_conv}"
        if self.repo is not None and self._db_healthy:
            try:
                if not self.repo.conversation_owned_by(full_sid, clean_owner):
                    return []
                messages = self.repo.get_messages(full_sid)
                with self.lock:
                    cached = self.data.setdefault("sessions", {}).setdefault(full_sid, {"messages": []})
                    cached["messages"] = messages
                return messages
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False
        with self.lock:
            sess = (self.data.get("sessions") or {}).get(full_sid)
            return list(sess.get("messages", [])) if isinstance(sess, dict) else []

    def list_conversations(self, limit: int = 100, owner_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return durable chat summaries scoped strictly to `owner_id` (fail closed)."""
        clean_owner = str(owner_id or "").strip()
        if not clean_owner:
            return []
        if self.repo is not None and self._db_healthy:
            try:
                db_user_id = self.repo.get_user_id_by_external(clean_owner)
                if not db_user_id:
                    return []
                conversations = self.repo.list_conversations(user_id=db_user_id, limit=limit)
                result = []
                prefix = f"{clean_owner}:"
                for conversation in conversations:
                    if not conversation.get("messageCount"):
                        continue
                    raw_id = str(conversation.get("id") or "")
                    messages = self.repo.get_messages(raw_id, limit=200)
                    stored_title = str(conversation.get("title") or "").strip()
                    # Older conversations were initialized with this placeholder.
                    # It must not win over a later substantive user topic.
                    if stored_title.lower() in {"", "untitled research chat", "new research"}:
                        stored_title = self._conversation_title_from_messages(messages)
                    public_id = raw_id[len(prefix):] if raw_id.startswith(prefix) else raw_id
                    result.append({**conversation, "id": public_id, "title": stored_title})
                return result
            except Exception as e:
                print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                self._db_healthy = False

        with self.lock:
            summaries = []
            prefix = f"{clean_owner}:"
            for sid, session in self.data.get("sessions", {}).items():
                if not sid.startswith(prefix):
                    continue
                messages = session.get("messages", [])
                if not messages:
                    continue
                stored_title = str(session.get("title") or "").strip()
                if stored_title.lower() in {"", "untitled research chat", "new research"}:
                    stored_title = self._conversation_title_from_messages(messages)
                summaries.append({
                    "id": sid[len(prefix):],
                    "title": stored_title,
                    "status": session.get("status"),
                    "createdAt": messages[0].get("timestamp"),
                    "updatedAt": messages[-1].get("timestamp"),
                    "messageCount": len(messages),
                })
            summaries.sort(key=lambda item: item.get("updatedAt") or "", reverse=True)
            return summaries[:limit]

    @staticmethod
    def _conversation_title(first_user_message: str) -> str:
        compact = " ".join((first_user_message or "").split())
        if not compact:
            return "Untitled research chat"
        return compact[:77].rstrip() + ("…" if len(compact) > 77 else "")

    @classmethod
    def _conversation_title_from_messages(cls, messages: List[Dict[str, Any]]) -> str:
        """Prefer the first substantive user turn over a greeting-only opener."""
        generic = {"hi", "hello", "hey", "hello there", "hi there", "good morning", "good evening"}
        user_turns = [" ".join(str(m.get("content") or "").split())
                      for m in messages if m.get("role") == "user"]
        candidate = next((text for text in user_turns
                          if len(text.split()) >= 3 and text.lower().strip("!?.") not in generic), "")
        if not candidate:
            candidate = next((text for text in user_turns if text.lower().strip("!?.") not in generic), "")
        lower = candidate.lower()
        if "fraud" in lower and any(word in lower for word in ("train", "model", "detect", "predict")):
            return "Fraud detection model design"
        return cls._conversation_title(candidate)

    def reconcile_stale_runs(self) -> List[str]:
        """Mark runs stuck in a non-terminal state as FAILED (startup reconciliation).

        Pipeline runs live in background threads of a single process. After a
        server restart no thread exists anymore, so any project still marked
        QUEUED / IN_PROGRESS / RUNNING is a ghost run: it can never progress and
        would block resume / duplicate-launch logic. Projects the user paused
        explicitly (PAUSED) are left untouched so their intent survives.
        """
        with self.lock:
            if self.repo is not None and self._db_healthy:
                try:
                    return self.repo.reconcile_stale_runs()
                except Exception as e:
                    print(f"[STORE DB WARNING] error_type={type(e).__name__}")
                    self._db_healthy = False
            # File-backend reconciliation (legacy in-memory path).
            import datetime
            reconciled: List[str] = []
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            for pid, proj in self.data.get("projects", {}).items():
                if proj.get("status") in ("QUEUED", "IN_PROGRESS", "RUNNING"):
                    proj["status"] = "FAILED"
                    proj["errorDetail"] = "Research interrupted: the server restarted while the pipeline was running."
                    proj.setdefault("agentLogs", []).append({
                        "timestamp": now,
                        "agent": "RESEARCH_ORCHESTRATOR",
                        "message": "Server restart detected: the interrupted run was marked FAILED. Resume to relaunch the research pipeline.",
                        "status": "FAILED",
                    })
                    proj.setdefault("events", []).append({
                        "type": "research.interrupted",
                        "timestamp": now,
                        "details": {},
                    })
                    reconciled.append(pid)
            if reconciled:
                self.save()
            return reconciled

    # ------------------------------------------------------------ DB plumbing
    def _db_write(self, db_fn, file_fallback):
        """Run a Postgres write; on failure degrade to the file backend once."""
        try:
            db_fn()
        except Exception as e:
            print(f"[STORE DB WARNING] operation=write error_type={type(e).__name__}")
            self._db_healthy = False
            if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
                return
            try:
                file_fallback()
            except Exception as fe:
                print(f"[STORE SAVE WARNING]: {fe}")

    def using_postgres(self) -> bool:
        """True when the Postgres repository is active and healthy."""
        return self.repo is not None and self._db_healthy

    def database_health(self) -> bool:
        """Run a real SELECT 1 against the configured repository with automatic recovery."""
        if self.repo is None:
            if not DB_DISABLED and os.environ.get("DATABASE_URL", "").strip():
                now = time.monotonic()
                if now - getattr(self, "_last_db_retry", 0.0) > 30.0:
                    self._last_db_retry = now
                    self.repo = self._make_repo()
                    self.backend = self.repo
            if self.repo is None:
                return False
        try:
            self._db_healthy = bool(self.repo.health_check())
        except Exception:
            self._db_healthy = False
        return self._db_healthy

    def database_diagnostics(self) -> Dict[str, Any]:
        """Return safe, credential-free database diagnostics."""
        url = (os.environ.get("DATABASE_URL") or "").strip()
        is_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
        if DB_DISABLED or not url:
            return {
                "configured": False,
                "connected": False,
                "type": "ephemeral_serverless" if is_serverless else "sqlite_local",
                "durability": "ephemeral" if is_serverless else "durable_local",
                "pgvector": False,
                "reason": "DATABASE_URL is not configured" if not url else "Database disabled by STORE_DB_DISABLED",
            }
        
        healthy = self.database_health()
        if healthy and self.repo:
            diag = self.repo.diagnostics() if hasattr(self.repo, "diagnostics") else {"connected": True}
            diag["connected"] = True
            diag["type"] = "postgresql"
            diag["durability"] = "durable"
            return diag
        
        err = getattr(self.repo, "_last_error", None) if self.repo else getattr(self, "_init_db_error", "Connection failed")
        host = "unknown"
        port = 5432
        try:
            import urllib.parse
            p = urllib.parse.urlparse(url)
            host = p.hostname or "unknown"
            port = p.port or 5432
        except Exception:
            try:
                netloc_part = url.rsplit("@", 1)[-1].split("/", 1)[0].split("?", 1)[0]
                if ":" in netloc_part:
                    h, pt = netloc_part.split(":", 1)
                    host = h or "unknown"
                    port = int(pt) if pt.isdigit() else 5432
                else:
                    host = netloc_part or "unknown"
            except Exception:
                pass
        return {
            "configured": True,
            "connected": False,
            "type": "ephemeral_serverless" if is_serverless else "sqlite_local",
            "durability": "ephemeral" if is_serverless else "durable_local",
            "host": host,
            "port": port,
            "pgvector": False,
            "error": err,
            "warning": "PostgreSQL is unavailable. Data will NOT persist across serverless instances." if is_serverless else "PostgreSQL is unavailable. Using local SQLite."
        }

    # -----------------------------------------------------------------------
    # Conversation deletion & User Account Management (Sign Up / Sign In / Rename)
    # -----------------------------------------------------------------------
    def delete_conversation(self, conversation_id: str, owner_id: str) -> bool:
        """Delete a conversation strictly owned by `owner_id`."""
        if not conversation_id or not owner_id:
            return False
        full_sid = f"{owner_id}:{conversation_id}"
        deleted = False
        if self.repo is not None and self._db_healthy:
            try:
                if self.repo.conversation_owned_by(full_sid, owner_id) or self.repo.conversation_owned_by(conversation_id, owner_id):
                    self.repo._execute("DELETE FROM messages WHERE conversation_id IN (%s, %s)", (full_sid, conversation_id))
                    self.repo._execute("DELETE FROM conversations WHERE id IN (%s, %s)", (full_sid, conversation_id))
                    deleted = True
            except Exception as e:
                print(f"[STORE DB WARNING] delete_conversation error_type={type(e).__name__}")
                self._db_healthy = False
        with self.lock:
            sessions = self.data.get("sessions", {})
            if full_sid in sessions:
                sessions.pop(full_sid, None)
                self.save()
                deleted = True
        return deleted

    def rename_conversation(self, conversation_id: str, owner_id: str, title: str) -> Optional[Dict[str, Any]]:
        """Rename a conversation strictly owned by `owner_id`."""
        clean_title = " ".join(str(title or "").split()).strip()[:120]
        if not conversation_id or not owner_id or not clean_title:
            return None
        full_sid = f"{owner_id}:{conversation_id}"
        renamed = False
        if self.repo is not None and self._db_healthy:
            try:
                if self.repo.conversation_owned_by(full_sid, owner_id) or self.repo.conversation_owned_by(conversation_id, owner_id):
                    self.repo._execute(
                        "UPDATE conversations SET title = %s, updated_at = now() WHERE id IN (%s, %s)",
                        (clean_title, full_sid, conversation_id),
                    )
                    renamed = True
            except Exception as e:
                print(f"[STORE DB WARNING] rename_conversation error_type={type(e).__name__}")
                self._db_healthy = False
        with self.lock:
            sessions = self.data.get("sessions", {})
            if full_sid in sessions:
                sessions[full_sid]["title"] = clean_title
                self.save()
                renamed = True
        if not renamed:
            return None
        return {"id": conversation_id, "conversationId": conversation_id, "title": clean_title}

    def save_upload_chunk(self, upload_id: str, owner_id: str, chunk_index: int, data_bytes: bytes) -> None:
        """Persist a single binary upload chunk (base64) for serverless-safe reassembly."""
        import base64
        safe_uid = "".join(ch for ch in str(upload_id or "") if ch.isalnum() or ch in ("-", "_"))[:64]
        if not safe_uid or not owner_id:
            raise ValueError("Invalid upload_id or owner.")
        b64 = base64.b64encode(data_bytes).decode("ascii")
        key = f"{owner_id}:{safe_uid}:{int(chunk_index)}"
        if self.repo is not None and self._db_healthy:
            self._kv_repo_execute(
                "INSERT INTO kv_store (namespace, key, value, updated_at) VALUES (%s, %s, %s::jsonb, now()) "
                "ON CONFLICT (namespace, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                ("upload_chunks", key, json.dumps({"b64": b64})),
            )
            return
        with self.lock:
            bucket = self.data.setdefault("_upload_chunks", {})
            bucket[key] = b64

    def assemble_upload_chunks(self, upload_id: str, owner_id: str, total_chunks: int, max_bytes: int = 10 * 1024 * 1024) -> bytes:
        """Reassemble and clean up uploaded chunks for `owner_id`, enforcing `max_bytes`."""
        import base64
        safe_uid = "".join(ch for ch in str(upload_id or "") if ch.isalnum() or ch in ("-", "_"))[:64]
        if not safe_uid or not owner_id or total_chunks <= 0 or total_chunks > 32:
            raise ValueError("Invalid chunked upload parameters.")
        parts: List[bytes] = []
        total_len = 0
        if self.repo is not None and self._db_healthy:
            try:
                for idx in range(total_chunks):
                    key = f"{owner_id}:{safe_uid}:{idx}"
                    row = self._kv_repo_query_one(
                        "SELECT value FROM kv_store WHERE namespace = %s AND key = %s",
                        ("upload_chunks", key),
                    )
                    if not row or not isinstance(row.get("value"), dict) or not row["value"].get("b64"):
                        raise ValueError(f"Missing upload chunk {idx + 1} of {total_chunks}.")
                    chunk_bytes = base64.b64decode(row["value"]["b64"])
                    total_len += len(chunk_bytes)
                    if total_len > max_bytes:
                        raise ValueError(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
                    parts.append(chunk_bytes)
            finally:
                for idx in range(total_chunks):
                    try:
                        self._kv_repo_execute(
                            "DELETE FROM kv_store WHERE namespace = %s AND key = %s",
                            ("upload_chunks", f"{owner_id}:{safe_uid}:{idx}"),
                        )
                    except Exception:
                        pass
            return b"".join(parts)

        with self.lock:
            bucket = self.data.setdefault("_upload_chunks", {})
            try:
                for idx in range(total_chunks):
                    key = f"{owner_id}:{safe_uid}:{idx}"
                    b64 = bucket.get(key)
                    if not b64:
                        raise ValueError(f"Missing upload chunk {idx + 1} of {total_chunks}.")
                    chunk_bytes = base64.b64decode(b64)
                    total_len += len(chunk_bytes)
                    if total_len > max_bytes:
                        raise ValueError(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
                    parts.append(chunk_bytes)
            finally:
                for idx in range(total_chunks):
                    bucket.pop(f"{owner_id}:{safe_uid}:{idx}", None)
        return b"".join(parts)

    @staticmethod
    def _hash_password(password: str, salt_hex: Optional[str] = None) -> str:
        import hashlib
        salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
        derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return f"scrypt${salt.hex()}${derived.hex()}"

    @classmethod
    def _verify_password(cls, password: str, stored_hash: str) -> bool:
        import hmac as _hmac
        parts = str(stored_hash or "").split("$")
        if len(parts) != 3 or parts[0] != "scrypt":
            return False
        expected = cls._hash_password(password, salt_hex=parts[1])
        return _hmac.compare_digest(expected, stored_hash)

    @staticmethod
    def _public_user(record: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": record["id"],
            "email": record["email"],
            "displayName": record.get("displayName") or record["email"].split("@")[0],
            "authProvider": record.get("authProvider") or "password",
            "createdAt": record.get("createdAt"),
        }

    @staticmethod
    def _is_deployed_env() -> bool:
        return bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))

    def _ensure_kv_table(self) -> None:
        if self.repo is None:
            return
        self.repo._execute(
            "CREATE TABLE IF NOT EXISTS kv_store ("
            "namespace TEXT NOT NULL, "
            "key TEXT NOT NULL, "
            "value JSONB NOT NULL, "
            "updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
            "PRIMARY KEY (namespace, key))"
        )

    def _kv_repo_query_one(self, sql: str, params: tuple = ()) -> Any:
        last_exc = None
        for attempt in range(3):
            try:
                return self.repo._query_one(sql, params)
            except Exception as e:
                last_exc = e
                print(f"[AUTH KV LOAD WARNING] attempt={attempt + 1} error_type={type(e).__name__}")
                if "kv_store" in str(e).lower() and ("does not exist" in str(e).lower() or "undefinedtable" in type(e).__name__.lower()):
                    try:
                        self._ensure_kv_table()
                        continue
                    except Exception:
                        pass
                if hasattr(self.repo, "close"):
                    try:
                        self.repo.close()
                    except Exception:
                        pass
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))
        raise RuntimeError("Account storage is temporarily unavailable.") from last_exc

    def _kv_repo_execute(self, sql: str, params: tuple = ()) -> None:
        last_exc = None
        for attempt in range(3):
            try:
                self.repo._execute(sql, params)
                return
            except Exception as e:
                last_exc = e
                print(f"[AUTH KV SAVE WARNING] attempt={attempt + 1} error_type={type(e).__name__}")
                if "kv_store" in str(e).lower() and ("does not exist" in str(e).lower() or "undefinedtable" in type(e).__name__.lower()):
                    try:
                        self._ensure_kv_table()
                        continue
                    except Exception:
                        pass
                if hasattr(self.repo, "close"):
                    try:
                        self.repo.close()
                    except Exception:
                        pass
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))
        raise RuntimeError("Account storage is temporarily unavailable. Please try again.") from last_exc

    @staticmethod
    def _decode_kv_val(row: Any) -> Any:
        if not row:
            return None
        val = row[0] if isinstance(row, (list, tuple)) else row.get("value")
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return None
        return val

    def _kv_load_users(self) -> Dict[str, Dict[str, Any]]:
        if self.repo is not None:
            row = self._kv_repo_query_one(
                "SELECT value FROM kv_store WHERE namespace = %s AND key = %s",
                ("auth", "atlas_auth_users"),
            )
            data = self._decode_kv_val(row)
            if isinstance(data, dict):
                return data
            return {}
        return dict(self.data.get("users") or {})

    def _kv_save_users(self, users: Dict[str, Dict[str, Any]]) -> None:
        self.data["users"] = users
        self.save()
        if self.repo is not None:
            self._kv_repo_execute(
                "INSERT INTO kv_store (namespace, key, value) VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (namespace, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                ("auth", "atlas_auth_users", json.dumps(users)),
            )

    def _kv_get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if self.repo is not None:
            row = self._kv_repo_query_one(
                "SELECT value FROM kv_store WHERE namespace = %s AND key = %s",
                ("auth_user", user_id),
            )
            data = self._decode_kv_val(row)
            if isinstance(data, dict) and data.get("id"):
                return data
            legacy = self._kv_load_users()
            rec = legacy.get(user_id)
            if isinstance(rec, dict):
                try:
                    self._kv_save_user_record(rec)
                except Exception:
                    pass
                return rec
            return None
        rec = (self.data.get("users") or {}).get(user_id)
        return dict(rec) if isinstance(rec, dict) else None

    def _kv_get_user_by_email(self, norm_email: str) -> Optional[Dict[str, Any]]:
        if self.repo is not None:
            idx_row = self._kv_repo_query_one(
                "SELECT value FROM kv_store WHERE namespace = %s AND key = %s",
                ("auth_email", norm_email),
            )
            idx = self._decode_kv_val(idx_row)
            if isinstance(idx, dict) and idx.get("id"):
                rec = self._kv_get_user_by_id(idx["id"])
                if rec:
                    return rec
            legacy = self._kv_load_users()
            for rec in legacy.values():
                if isinstance(rec, dict) and str(rec.get("email") or "").lower() == norm_email:
                    try:
                        self._kv_save_user_record(rec)
                    except Exception:
                        pass
                    return rec
            return None
        for rec in (self.data.get("users") or {}).values():
            if isinstance(rec, dict) and str(rec.get("email") or "").lower() == norm_email:
                return dict(rec)
        return None

    def _kv_save_user_record(self, record: Dict[str, Any]) -> None:
        uid = record["id"]
        norm_email = str(record.get("email") or "").strip().lower()
        users = self.data.setdefault("users", {})
        users[uid] = record
        self.save()
        if self.repo is not None:
            upsert_sql = (
                "INSERT INTO kv_store (namespace, key, value) VALUES (%s, %s, %s::jsonb) "
                "ON CONFLICT (namespace, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
            )
            self._kv_repo_execute(upsert_sql, ("auth_user", uid, json.dumps(record)))
            if norm_email:
                self._kv_repo_execute(upsert_sql, ("auth_email", norm_email, json.dumps({"id": uid})))

    def create_user_account(self, email: str, password: str, display_name: str = "") -> Dict[str, Any]:
        norm_email = str(email or "").strip().lower()
        if not norm_email or "@" not in norm_email or len(norm_email) > 254:
            raise ValueError("Please enter a valid email address.")
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")
        clean_name = " ".join(str(display_name or "").split())[:80] or norm_email.split("@")[0]
        if self._is_deployed_env() and self.repo is None:
            raise RuntimeError("Account storage is unavailable.")
        with self.lock:
            existing = self._kv_get_user_by_email(norm_email)
            if existing:
                raise ValueError("An account with this email already exists.")
            import uuid as _uuid
            import datetime as _dt
            uid = f"usr-{_uuid.uuid4().hex[:16]}"
            record = {
                "id": uid,
                "email": norm_email,
                "displayName": clean_name,
                "passwordHash": self._hash_password(password),
                "createdAt": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }
            if self.repo is not None:
                last_owner_exc = None
                for attempt in range(3):
                    try:
                        self.repo.get_or_create_user(uid, display_name=clean_name)
                        last_owner_exc = None
                        break
                    except Exception as e:
                        last_owner_exc = e
                        if hasattr(self.repo, "close"):
                            try:
                                self.repo.close()
                            except Exception:
                                pass
                        if attempt < 2:
                            time.sleep(0.15 * (attempt + 1))
                if last_owner_exc is not None:
                    raise RuntimeError("Account storage is temporarily unavailable. Please try again.") from last_owner_exc
            self._kv_save_user_record(record)
            return self._public_user(record)

    def authenticate_user_account(self, email: str, password: str) -> Optional[Dict[str, Any]]:
        norm_email = str(email or "").strip().lower()
        if not norm_email or not password:
            return None
        if self._is_deployed_env() and self.repo is None:
            raise RuntimeError("Account storage is unavailable.")
        with self.lock:
            record = self._kv_get_user_by_email(norm_email)
            if record and self._verify_password(password, record.get("passwordHash", "")):
                return self._public_user(record)
        return None

    def get_user_account(self, user_id: str) -> Optional[Dict[str, Any]]:
        if not user_id or not str(user_id).startswith("usr-"):
            return None
        if self._is_deployed_env() and self.repo is None:
            raise RuntimeError("Account storage is unavailable.")
        with self.lock:
            record = self._kv_get_user_by_id(user_id)
            if record:
                return self._public_user(record)
            if self.repo is not None:
                try:
                    row = self._kv_repo_query_one(
                        "SELECT external_id, email, name, created_at FROM users WHERE external_id = %s",
                        (user_id,),
                    )
                    if row:
                        ext_id = row[0] if isinstance(row, (list, tuple)) else row.get("external_id")
                        email = row[1] if isinstance(row, (list, tuple)) else row.get("email")
                        name = row[2] if isinstance(row, (list, tuple)) else row.get("name")
                        created = row[3] if isinstance(row, (list, tuple)) else row.get("created_at")
                        recovered = {
                            "id": ext_id or user_id,
                            "email": email or "",
                            "displayName": name or (email.split("@")[0] if email else "Researcher"),
                            "authProvider": "google" if not email else "oauth",
                            "createdAt": created.isoformat() if hasattr(created, "isoformat") else created,
                        }
                        self._kv_save_user_record(recovered)
                        return self._public_user(recovered)
                except Exception as e:
                    print(f"[AUTH USER FALLBACK WARNING] error_type={type(e).__name__}")
            return None

    def upsert_oauth_user(
        self,
        email: str,
        display_name: str = "",
        provider: str = "google",
        provider_sub: str = "",
    ) -> Dict[str, Any]:
        """Create or load a verified OAuth user account (e.g., Google Sign-In) and persist it."""
        norm_email = str(email or "").strip().lower()
        if not norm_email or "@" not in norm_email or len(norm_email) > 254:
            raise ValueError("A verified email address is required.")
        clean_name = " ".join(str(display_name or "").split())[:80] or norm_email.split("@")[0]
        with self.lock:
            existing = self._kv_get_user_by_email(norm_email)
            if existing:
                if provider_sub and not existing.get("providerSub"):
                    existing["providerSub"] = str(provider_sub)
                if provider and not existing.get("authProvider"):
                    existing["authProvider"] = provider
                if not existing.get("displayName"):
                    existing["displayName"] = clean_name
                self._kv_save_user_record(existing)
                if self.repo is not None:
                    try:
                        self.repo.get_or_create_user(
                            existing["id"],
                            display_name=existing.get("displayName") or clean_name,
                        )
                    except Exception:
                        pass
                return self._public_user(existing)

            import uuid as _uuid
            import datetime as _dt
            uid = f"usr-{_uuid.uuid4().hex[:16]}"
            record = {
                "id": uid,
                "email": norm_email,
                "displayName": clean_name,
                "authProvider": provider,
                "providerSub": str(provider_sub or ""),
                "passwordHash": "",
                "createdAt": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }
            self._kv_save_user_record(record)
            if self.repo is not None:
                try:
                    self.repo.get_or_create_user(uid, display_name=clean_name)
                except Exception:
                    pass
            return self._public_user(record)

    def update_user_display_name(self, user_id: str, new_name: str) -> Optional[Dict[str, Any]]:
        clean_name = " ".join(str(new_name or "").split())
        if not clean_name:
            raise ValueError("Display name cannot be empty.")
        if len(clean_name) > 80:
            raise ValueError("Display name must be 80 characters or fewer.")
        with self.lock:
            record = self._kv_get_user_by_id(user_id)
            if not record:
                return None
            record["displayName"] = clean_name
            self._kv_save_user_record(record)
            if self.repo is not None:
                try:
                    self._kv_repo_execute(
                        "UPDATE users SET display_name = %s WHERE external_id = %s",
                        (clean_name, user_id),
                    )
                except Exception:
                    pass
            return self._public_user(record)

store = ResearchStore()
