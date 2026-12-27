"""Published commercial terms: currency and scope must survive retrieval."""
from pathlib import Path
from noetfield_governance.chatbot_knowledge import knowledge_manifest_violations, select_relevant_excerpt
ROOT=Path(__file__).resolve().parents[2]

def test_published_prices_are_in_retrieval_context():
    assert not knowledge_manifest_violations()
    ctx=select_relevant_excerpt("Diagnostic Sprint for Canadian SME, Company OS sales, Copilot and Trust Brief pricing",max_chars=18000)
    for fact in ("CAD $2,500","CAD $750","US$2,000","US$10,000","currency not stated"):
        assert fact.lower() in ctx.lower(),fact

def test_actual_offer_sources_support_the_distinctions():
    def read(name): return (ROOT/name).read_text()
    diagnostic=read("intelligence/intake/index.html")
    assert "$2,500 CAD" in diagnostic and "$2,500–$5,000" in diagnostic
    assert "$8,000+" in diagnostic and "$3,000/mo" in diagnostic
    assert "CAD $750" in read("company-os/index.html")
    governance=read("trust-brief/intake/index.html")
    for source in ("US$10,000","US$2,000","CAD $2,000–$10,000"):
        assert source in governance
    pricing=read("data/chatbot/knowledge/pricing-matrix.md")
    assert "CAD $2,000–$10,000 planning band, not the Starter checkout" in pricing
    assert "Standard US$10,000 checkout" in pricing
    assert "CAD $8,000" not in pricing and "CAD $3,000/month" not in pricing
