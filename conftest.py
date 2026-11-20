"""Shared test setup: no test may write to the real question log, settings or flags (they hold real student data)."""
import pytest


@pytest.fixture(scope="session", autouse=True)
def _the_live_index_is_a_throwaway_copy(tmp_path_factory):
    """Some tests (retrieval regression, access, search, dissection guides) run against the LIVE search index. Opening a Chroma database writes to its sqlite file even for a
    read, so a test run used to change data/index_versions/v1/chroma/chroma.sqlite3 (found in the Step 7 load test with a before/after SHA-256 manifest). The whole session now uses a
    temporary COPY of the live index (deleted afterwards): the real data/ folder is only read. Nothing happens when there is no live index (a fresh clone)."""
    import shutil
    from src.retrieval import index, search
    live = index.INDEX_DIR.resolve()
    if not (live / "chunks.jsonl").exists() or not (live / "chroma").exists() or getattr(index.INDEX_DIR, "_av_copy", False):
        yield
        return
    copy = tmp_path_factory.mktemp("live_index_copy") / "index"
    shutil.copytree(live, copy)
    old = [(index, "INDEX_DIR", index.INDEX_DIR), (index, "CHUNKS_PATH", index.CHUNKS_PATH), (index, "CHROMA_DIR", index.CHROMA_DIR),
           (search, "CHUNKS_PATH", search.CHUNKS_PATH), (search, "CHROMA_DIR", search.CHROMA_DIR)]
    index.INDEX_DIR, index.CHUNKS_PATH, index.CHROMA_DIR = copy, copy / "chunks.jsonl", copy / "chroma"
    search.CHUNKS_PATH, search.CHROMA_DIR = copy / "chunks.jsonl", copy / "chroma"
    try:
        yield
    finally:
        for m, a, v in old:
            setattr(m, a, v)
        shutil.rmtree(copy.parent, ignore_errors=True)


@pytest.fixture(autouse=True)
def _never_touch_real_runtime_files(tmp_path, monkeypatch):
    from src import appstate, auth, chat_store, guide_store, usage, web_fallback
    monkeypatch.setattr(appstate, "DB_PATH", tmp_path / "default_app_state.db")       # accounts, flags, verified fixes, question log, settings: never the real ones
    monkeypatch.setattr(appstate, "LEGACY_DIR", tmp_path / "default_legacy")           # where the OLD json files would be: an empty temp folder
    monkeypatch.delenv("ANATOVISION_USERS_PATH", raising=False)
    appstate.forget_readers()
    auth._cache.update(key=None, users={})
    from src.quiz import store as quiz_store
    from src.modes import qa
    monkeypatch.setattr(usage, "QUESTION_LOG_PATH", tmp_path / "default_question_log.jsonl")
    monkeypatch.setattr(usage, "SETTINGS_PATH", tmp_path / "default_settings.json")
    monkeypatch.setattr(qa, "FLAGS_PATH", tmp_path / "default_flags.jsonl")
    monkeypatch.setattr(web_fallback, "CACHE_DIR", tmp_path / "default_web_cache")
    monkeypatch.setattr(chat_store, "DB_PATH", tmp_path / "default_chats.db")
    monkeypatch.setattr(guide_store, "DB_PATH", tmp_path / "default_guide_sessions.db")
    monkeypatch.setattr(quiz_store, "DB_PATH", tmp_path / "default_quizzes.db")
    from src import guide_marks
    monkeypatch.setattr(guide_marks, "DB_PATH", tmp_path / "default_marks.db")
    from src.qbank import store as qbank_db
    monkeypatch.setattr(qbank_db, "DB_PATH", tmp_path / "default_bank" / "bank.db")
    from src import gateway, grader, notes_manager
    monkeypatch.setattr(gateway, "DB_PATH", tmp_path / "default_gateway_usage.db")
    from src import answer_cache, ratelimit
    monkeypatch.setattr(answer_cache, "DB_PATH", tmp_path / "default_answer_cache.db")
    monkeypatch.setattr(ratelimit, "DB_PATH", tmp_path / "default_ratelimit.db")
    gateway.reset()                              # a fresh limiter and daily counter for every test
    monkeypatch.setattr(notes_manager, "DB_PATH", tmp_path / "default_notes_manager.db")
    monkeypatch.setattr(grader, "DB_PATH", tmp_path / "default_grader_cache.db")
    monkeypatch.setenv("GRADER_MODE", "off")     # grading calls a second model: only the tests that fake that model turn it on
    monkeypatch.setenv("QUIZ_LLM_PROVIDER", "bullsai")   # tests never build the real Claude client
    monkeypatch.setenv("RERANK", "off")          # no test calls the reranker unless it enables it with a mock
    monkeypatch.setenv("WEB_FALLBACK", "off")    # no test touches the network unless it turns the web on AND fakes the lookup
    monkeypatch.setenv("WEB_ALLOW_WIKIPEDIA", "off")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    # a fresh clone has no .env: the tests that build a client with a fake model still need the settings to exist (nothing here ever reaches the gateway)
    import os
    if not os.environ.get("BULLSAI_API_KEY"):
        monkeypatch.setenv("BULLSAI_API_KEY", "test-key-not-real")
    if not os.environ.get("BULLSAI_BASE_URL"):
        monkeypatch.setenv("BULLSAI_BASE_URL", "http://127.0.0.1:9/v1")


def pytest_sessionstart(session):
    """REVISION_STAGE=data/staging_v2 pytest ...: run the whole suite against the staged revised data (sections, guides, map, index, fact-check report)."""
    import os
    stage = os.environ.get("REVISION_STAGE")
    if stage:
        from pathlib import Path
        from src.ingest import stage as ST
        cm = ST.use(Path(stage).resolve())
        cm.__enter__()
        session.config._revision_stage = cm


def pytest_sessionfinish(session, exitstatus):
    cm = getattr(session.config, "_revision_stage", None)
    if cm is not None:
        cm.__exit__(None, None, None)
