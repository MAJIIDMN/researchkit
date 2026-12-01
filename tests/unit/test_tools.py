import pytest

from researchkit.core.notes import NotesStore
from researchkit.core.registry import FETCHERS, SEARCH
from researchkit.core.text import content_tokens, overlap, sentences
from researchkit.core.trace import MemorySink, Tracer
from researchkit.tools.corpus import load_corpus
from researchkit.tools.toolbox import Toolbox, ToolCallLimit

pytestmark = pytest.mark.anyio


def test_corpus_pages_have_urls_and_text(fixtures_path):
    pages = load_corpus(fixtures_path)
    assert len(pages) >= 8
    assert all(p.url.startswith("https://") and p.text for p in pages.values())


async def test_fixture_search_ranks_the_topical_page_first(fixtures_path):
    search = SEARCH.create({"impl": "fixture", "path": fixtures_path})
    hits = await search.search("tidal plant capacity megawatts", 3)
    assert hits[0].url == "https://marrow-isle.example/energy"
    assert "6 megawatts" in hits[0].snippet


async def test_fixture_search_returns_nothing_for_unknown_terms(fixtures_path):
    search = SEARCH.create({"impl": "fixture", "path": fixtures_path})
    assert await search.search("zzzz qqqq", 3) == []


async def test_fixture_fetch_reports_missing_url_as_error(fixtures_path):
    fetcher = FETCHERS.create({"impl": "fixture", "path": fixtures_path})
    assert (await fetcher.fetch("https://nowhere.example/x")).error


def _box(fixtures_path, sink=None):
    return Toolbox(
        SEARCH.create({"impl": "fixture", "path": fixtures_path}),
        FETCHERS.create({"impl": "fixture", "path": fixtures_path}),
        NotesStore(),
        Tracer("r", [sink or MemorySink()]),
    )


async def test_session_enforces_its_call_allowance(fixtures_path):
    session = _box(fixtures_path).session("researcher[s1]", max_calls=1)
    await session.search("kelp")
    with pytest.raises(ToolCallLimit):
        await session.fetch("https://marrow-isle.example/kelp-farming")


async def test_duplicate_query_and_cached_page_cost_nothing(fixtures_path):
    sink = MemorySink()
    box = _box(fixtures_path, sink)
    a, b = box.session("a", 5), box.session("b", 5)
    await a.search("kelp farming")
    assert await b.search("Kelp  Farming") == []
    await a.fetch("https://marrow-isle.example/kelp-farming")
    await b.fetch("https://marrow-isle.example/kelp-farming")
    assert (a.calls_left, b.calls_left) == (3, 5)
    assert [e.event for e in sink.events] == ["tool.search", "tool.skip", "tool.fetch"]


def test_sentences_skip_headings_and_split_on_terminators():
    assert sentences("# Title\n\nOne. Two 2.5 units! Three?") == [
        "One.",
        "Two 2.5 units!",
        "Three?",
    ]


def test_overlap_ignores_stopwords():
    assert overlap("the kelp farms", "kelp farms grow") == 1.0
    assert overlap("", "anything") == 0.0


def test_content_tokens_stem_common_suffixes():
    assert content_tokens("recovered farms farming colonies colony") == [
        "recover",
        "farm",
        "farm",
        "colony",
        "colony",
    ]


async def test_a_failed_search_does_not_block_the_query_for_others(fixtures_path):
    box = _box(fixtures_path)
    empty = box.session("a", 0)
    with pytest.raises(ToolCallLimit):
        await empty.search("kelp farming")

    class Broken:
        async def search(self, query, k):
            raise ConnectionError("provider down")

    real = box._search
    box._search = Broken()
    with pytest.raises(ConnectionError):
        await box.session("b", 5).search("kelp farming")
    box._search = real
    assert await box.session("c", 5).search("kelp farming")
