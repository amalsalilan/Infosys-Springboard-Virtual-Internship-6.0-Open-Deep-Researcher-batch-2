from deep_research_from_scratch.citations import (
    render_bibliography,
    validate_and_render,
)
from deep_research_from_scratch.models import Source


def src(sid, url, **kw):
    return Source(id=sid, url=url, canonical_url=url, title=f"Title {sid}", publisher="ex.org",
                  retrieved_at="2026-01-01T00:00:00+00:00", snippet="An excerpt from the source.", **kw)


REG = {"S00000001": src("S00000001", "https://ex.org/1", published_at="2024-01-01"),
       "S00000002": src("S00000002", "https://ex.org/2")}


def test_resolves_renumbers_and_removes_fabricated_ids():
    draft = ("# T\n\n## Summary\n\nThe second source says something important here [S00000002]. "
             "Both sources agree on another important point [S00000001, S00000002]. "
             "This one cites a made-up source that does not exist [Sdeadbeef].\n")
    body, rep = validate_and_render(draft, REG)
    assert "[1]" in body and "[1][2]" in body and "Sdeadbeef" not in body
    assert rep.unresolved_markers == ["Sdeadbeef"]
    assert [c.source_id for c in rep.resolved] == ["S00000002", "S00000001"]
    assert 0 < rep.resolution_rate < 1
    assert rep.factual_sentences == 3 and rep.uncited_sentences == 1


def test_open_questions_and_headings_excluded_from_coverage():
    draft = "# T\n\n## Summary\n\nThis is a cited factual sentence about the topic [S00000001].\n\n## Open questions\n\n- Nobody knows what happens to the market next year at all.\n"
    _, rep = validate_and_render(draft, REG)
    assert rep.factual_sentences == 1 and rep.coverage == 1.0


def test_bibliography_comes_from_registry_not_model():
    _, rep = validate_and_render("Claim about the first source text goes here [S00000001].", REG)
    bib = render_bibliography(rep, REG)
    assert "[1] Title S00000001 — ex.org, published 2024-01-01" in bib and "https://ex.org/1" in bib
    _, rep2 = validate_and_render("Claim about the second source text goes here [S00000002].", REG)
    assert "publication date not provided" in render_bibliography(rep2, REG)
