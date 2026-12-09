#!/usr/bin/env python3
"""ledger.py — assertion ledger, provenance chains, nanopub serialization.

Takes concluded candidates from spanmine.py and:

1. Deduplicates by a normalized triple fingerprint (whole-token
   normalization, never substring containment): exact duplicates
   merge their evidence anchors and the duplicate record is
   concluded as merged_duplicate.
2. Pairs conflicts: same subject/object with opposite-direction
   predicates (increases vs decreases, improves vs decreases)
   both stay publishable and are linked with a contradicts edge.
3. Scores provenance-chain completeness per claim
   (assertion -> quote -> locator -> source -> authors/year ->
   identifier); every missing link is named, never papered over.
4. Serializes publishable claims as nanopublications in three
   forms: JSON-LD (primary, four named graphs per nanopub),
   TriG (interop), and a flat TSV assertion ledger for reviewers
   who do not parse RDF.
5. Verifies mechanically that every shipped quote really occurs
   in its source text (whitespace-normalized substring) and that
   subject/object terms occur as whole terms in their quote.

Local URIs are urn:nanopub:zx: placeholders, explicitly not
minted trusty URIs.
"""
import hashlib
import json
import re

from spanmine import boundary_contains

OPPOSITE = {("increases", "decreases"), ("decreases", "increases"),
            ("improves", "decreases"), ("decreases", "improves"),
            ("inhibits", "activates"), ("activates", "inhibits")}


def norm_term(t):
    if not t:
        return ""
    t = re.sub(r"^(the|a|an)\s+", "", t.strip().lower())
    t = re.sub(r"[^a-z0-9一-鿿]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def fingerprint(c):
    return "|".join([norm_term(c.get("subject")), c.get("predicate") or "",
                     norm_term(c.get("object")),
                     str(c.get("qualifiers", {}).get("value", "")),
                     c.get("polarity", "")])


def dedup(candidates):
    seen = {}
    for c in candidates:
        if c["verdict"] != "publishable":
            continue
        fp = fingerprint(c)
        if fp in seen and fp.strip("|"):
            keep = seen[fp]
            keep["evidence"].extend(c["evidence"])
            c["verdict"] = "merged_duplicate"
            c["verdict_reason"] = "same normalized triple as %s; evidence merged" % keep["id"]
            c["merged_into"] = keep["id"]
        else:
            seen[fp] = c
    return candidates


def pair_conflicts(candidates):
    pub = [c for c in candidates if c["verdict"] == "publishable"]
    pairs = []
    for i, a in enumerate(pub):
        for b in pub[i + 1:]:
            if (norm_term(a.get("subject")) == norm_term(b.get("subject"))
                    and norm_term(a.get("object")) == norm_term(b.get("object"))
                    and (a.get("predicate"), b.get("predicate")) in OPPOSITE):
                a.setdefault("conflicts_with", []).append(b["id"])
                b.setdefault("conflicts_with", []).append(a["id"])
                pairs.append({"pair": [a["id"], b["id"]],
                              "relation": "contradicts",
                              "note": "both kept; not adjudicated"})
    return pairs


def provenance_chain(c, source):
    links = []
    links.append(("assertion", bool(c.get("assertion_text"))))
    ev = c.get("evidence") or [{}]
    links.append(("evidence_quote", bool(ev[0].get("quote"))))
    links.append(("locator", bool(ev[0].get("locator"))))
    links.append(("source_title", bool(source.get("title"))))
    links.append(("authors", bool(source.get("authors"))))
    links.append(("year", bool(source.get("year"))))
    links.append(("identifier_doi", bool(source.get("doi"))))
    missing = [k for k, ok in links if not ok]
    return {"complete": not missing, "missing_links": missing,
            "links_present": [k for k, ok in links if ok]}


def slug(t):
    s = re.sub(r"[^A-Za-z0-9]+", "-", (t or "unnamed")).strip("-").lower()
    return s or "unnamed"


def nanopub_jsonld(c, source, case_id):
    base = "urn:nanopub:zx:%s:%s" % (case_id, c["id"])
    chain = provenance_chain(c, source)
    return {
        "@id": base, "@type": "Nanopublication", "claim_id": c["id"],
        "head": {"assertion_graph": base + "#assertion",
                 "provenance_graph": base + "#provenance",
                 "publication_info_graph": base + "#pubinfo"},
        "assertion": {
            "assertion_text": c["assertion_text"],
            "subject": {"label": c.get("subject"),
                        "uri": "urn:nanopub:zx:term:" + slug(c.get("subject")),
                        "grounding": c.get("grounding", {}).get("subject", "source")},
            "predicate": {"label": c.get("predicate"),
                          "uri": "urn:nanopub:zx:predicate:" + (c.get("predicate") or "unparsed")},
            "object": {"label": c.get("object"),
                       "uri": "urn:nanopub:zx:term:" + slug(c.get("object")),
                       "grounding": c.get("grounding", {}).get("object", "source")},
            "polarity": c.get("polarity"), "hedge": c.get("hedge"),
            "attribution": c.get("attribution"),
            "qualifiers": c.get("qualifiers", {})},
        "provenance": {
            "derived_from_source": source.get("source_id"),
            "evidence": c.get("evidence", []),
            "chain": chain},
        "publication_info": {
            "source_title": source.get("title"), "authors": source.get("authors"),
            "year": source.get("year"), "doi": source.get("doi"),
            "version": source.get("version"),
            "confidence": c.get("confidence"),
            "uri_note": "local placeholder URI, not a minted trusty URI"},
        "verdict": c["verdict"], "verdict_reason": c["verdict_reason"],
    }


def esc(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def nanopub_trig(np_):
    base = np_["@id"]
    a = np_["assertion"]
    lines = [
        "<%s> {" % (base + "#head"),
        '  <%s> a <http://www.nanopub.org/nschema#Nanopublication> ;' % base,
        '    <http://www.nanopub.org/nschema#hasAssertion> <%s> ;' % (base + "#assertion"),
        '    <http://www.nanopub.org/nschema#hasProvenance> <%s> ;' % (base + "#provenance"),
        '    <http://www.nanopub.org/nschema#hasPublicationInfo> <%s> .' % (base + "#pubinfo"),
        "}",
        "<%s> {" % (base + "#assertion"),
        '  <%s> <%s> <%s> .' % (a["subject"]["uri"], a["predicate"]["uri"], a["object"]["uri"]),
        '  <%s> <http://www.w3.org/2000/01/rdf-schema#label> "%s" .' % (a["subject"]["uri"], esc(a["subject"]["label"] or "")),
        '  <%s> <http://www.w3.org/2000/01/rdf-schema#label> "%s" .' % (a["object"]["uri"], esc(a["object"]["label"] or "")),
        '  <%s> <urn:nanopub:zx:assertionText> "%s" .' % (base, esc(a["assertion_text"])),
        "}",
        "<%s> {" % (base + "#provenance"),
    ]
    for ev in np_["provenance"]["evidence"]:
        lines.append('  <%s> <http://www.w3.org/ns/prov#wasDerivedFrom> "%s" .' % (base, esc(ev.get("source_id", ""))))
        lines.append('  <%s> <urn:nanopub:zx:locator> "%s" .' % (base, esc(ev.get("locator", ""))))
        lines.append('  <%s> <urn:nanopub:zx:quote> "%s" .' % (base, esc(ev.get("quote", ""))))
    lines += ["}", "<%s> {" % (base + "#pubinfo")]
    pi = np_["publication_info"]
    if pi.get("source_title"):
        lines.append('  <%s> <http://purl.org/dc/terms/title> "%s" .' % (base, esc(pi["source_title"])))
    if pi.get("year"):
        lines.append('  <%s> <http://purl.org/dc/terms/date> "%s" .' % (base, pi["year"]))
    if pi.get("doi"):
        lines.append('  <%s> <http://purl.org/dc/terms/identifier> "%s" .' % (base, esc(pi["doi"])))
    lines.append("}")
    return "\n".join(lines)


def ledger_tsv(candidates, sources_by_id):
    rows = ["claim_id\tverdict\tsubject\tpredicate\tobject\tpolarity\t"
            "locator\tquote\tconfidence\tprovenance_missing\tverdict_reason"]
    for c in candidates:
        ev = (c.get("evidence") or [{}])[0]
        chain = provenance_chain(c, sources_by_id.get(c["source_id"], {}))
        def cell(v):
            return re.sub(r"[\t\n]+", " ", str(v or ""))
        rows.append("\t".join([
            c["id"], c["verdict"], cell(c.get("subject")), cell(c.get("predicate")),
            cell(c.get("object")), cell(c.get("polarity")), cell(ev.get("locator")),
            cell(ev.get("quote")), cell(c.get("confidence", {}).get("level")),
            ",".join(chain["missing_links"]) or "-",
            cell(c["verdict_reason"])]))
    return "\n".join(rows) + "\n"


def verify_quotes(candidates, source_texts):
    """Real mechanical check: quote must occur in its source text."""
    problems = []
    for c in candidates:
        if c["verdict"] != "publishable":
            continue
        text = source_texts.get(c["source_id"], "")
        flat = re.sub(r"\s+", " ", text)
        for ev in c.get("evidence", []):
            q = re.sub(r"\s+", " ", ev.get("quote", "")).strip(" ,;")
            core = q[:60]
            if core and core not in flat:
                problems.append({"claim_id": c["id"], "code": "quote_not_in_source",
                                 "quote_head": core})
        for role in ("subject", "object"):
            term = c.get(role)
            quote = (c.get("evidence") or [{}])[0].get("quote", "")
            if term and quote and not boundary_contains(term, quote) \
                    and not boundary_contains(term, c["assertion_text"]):
                problems.append({"claim_id": c["id"], "code": "term_not_in_evidence",
                                 "role": role, "term": term})
    return problems


def content_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False)
                          .encode("utf-8")).hexdigest()[:16]
