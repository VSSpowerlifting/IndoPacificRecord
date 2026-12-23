#!/usr/bin/env python3
"""Institutional invariants of the Indo-Pacific Record database.

    invariants.py DB                         rules one generation must satisfy
    invariants.py --older OLD NEW            the same on NEW, plus what may and
                  [--accounted FILE]         may not change between generations
    invariants.py --carried BASE WRITER RESULT
                                             every change WRITER made to BASE is in
                                             RESULT: the lost-update test. Run it once
                                             per concurrent writer
    invariants.py --self-check DB            plants defects in copies of a real
                                             database and requires each to fail

Standard library only; imports nothing from the repository, so it judges the
stored data by the documented rules and not by the code under test.

--accounted: JSON list of {"rule", "key", "reason"}. Only rules marked
accountable below can be excused, one key at a time, and an unused entry fails.

Exit: 0 pass, 1 violation, 2 the check could not be made. 2 is never a pass.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from compare_db import Invalid, opened, q  # noqa: E402

TABLES = """article_categories articles bis_authenticated_official_observations
bis_authenticated_official_source_records categories daily_machine_records
daily_record_originals desks institutions japan_jcg_source_records
korea_corpus_admissions korea_official_source_records mindef_private_record_bindings
official_document_collection_runs official_document_versions regional_official_source_links
retired_article_urls schema_migrations scrape_runs shadow_promotions
singapore_mindef_source_records source_run_results sources treasury_official_observations
treasury_official_source_records uscc_official_observations uscc_official_source_records
uscc_press_source_records vietnam_article_provenance""".split()
TRIGGERS = """daily_machine_parent_insert daily_machine_parent_update
guard_retired_article_id_reuse mindef_public_no_expression_insert
mindef_public_no_expression_update mindef_public_no_machine_insert
mindef_public_no_machine_update mindef_source_identity_no_delete
mindef_source_identity_no_update""".split()
EXPRESSION = """title_original text_original title_english text_english summary_english
relevance_reasoning significance_reasoning processing_reason title_translation_claim
title_translation_attempt_source""".split()
# family -> table holding its parent link
PARENT = {"kr_policy_dapa_releases": "korea_official_source_records",
          "sg_mindef_releases": "singapore_mindef_source_records",
          "jp_jcg_press_en": "japan_jcg_source_records",
          "us_uscc_press_en": "uscc_press_source_records"}
FAILURES = {"listing_failure", "auth_failure", "access_challenged", "timeout", "fetch_failure",
            "extraction_failure", "analysis_failure", "adapter_error", "storage_failure"}
# table -> (key, whether a stored row may change at all)
KEYED = OrderedDict([
    ("bis_authenticated_official_observations", (("observed_on_utc",), False)),
    ("treasury_official_observations", (("observed_on_utc",), False)),
    ("uscc_official_observations", (("observed_on_utc",), False)),
    ("official_document_versions", (("source_family", "source_identity", "metadata_sha256"), False)),
    ("official_document_collection_runs", (("source_family", "source_run"), False)),
    ("retired_article_urls", (("url_sha256",), False)),
    ("schema_migrations", (("version",), False)),
    ("shadow_promotions", (("url",), False)),
    ("mindef_private_record_bindings", (("article_id",), False)),
    ("vietnam_article_provenance", (("source_identity",), False)),
    ("bis_authenticated_official_source_records", (("source_identity",), True)),
    ("treasury_official_source_records", (("source_identity",), True)),
    ("uscc_official_source_records", (("source_identity",), True)),
    ("singapore_mindef_source_records", (("source_identity",), True)),
    ("japan_jcg_source_records", (("source_identity",), True)),
    ("uscc_press_source_records", (("source_identity",), True)),
    ("korea_official_source_records", (("source_identity",), True)),
    ("regional_official_source_links", (("source_family", "source_identity"), True)),
    ("korea_corpus_admissions", (("source_identity",), True)),
    ("daily_machine_records", (("source_family", "source_identity"), True)),
    ("daily_record_originals", (("source_family", "source_identity"), True)),
    ("desks", (("desk_id",), True)), ("institutions", (("institution_id",), True)),
    ("categories", (("id",), True)), ("sources", (("id",), True)),
])
# Attribution and identity inside rows that are otherwise allowed to change.
FROZEN = ("canonical_official_url", "official_issuer", "official_publisher", "official_republisher",
          "publisher_posted_date", "first_seen_run", "first_observed_utc", "first_source_commit_sha",
          "first_attested_source_commit", "article_id", "desk", "slug", "desk_id", "institution_id",
          "first_seen_at_utc", "original_text_sha256", "admitted_at_utc")
CONTENT = ("title_original", "text_original", "published_date", "scraped_at", "content_hash")
ANALYSIS = ("relevance_score", "relevance_reasoning", "passed_relevance", "title_english",
            "text_english", "summary_english", "analyzed_at", "is_significant",
            "significance_reasoning", "model_id", "prompt_version")
ATTEMPTS = ("processing_attempts", "title_translation_attempts")
ACCOUNTABLE = {"content-changed", "decision-changed", "decision-lost", "category-lost", "row-changed", "attribution-changed",
               "released-withdrawn", "held-released", "row-removed", "attempts-cleared", "run-changed"}


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8", "surrogateescape")).hexdigest()


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


class Report:
    def __init__(self):
        self.bad, self.notes, self.checked = OrderedDict(), [], OrderedDict()

    def rule(self, name, population):
        self.checked[name] = self.checked.get(name, 0) + population

    def fail(self, name, key, detail=""):
        self.bad.setdefault(name, OrderedDict())[str(key)] = detail


def rows(con, sql, args=()):
    cur = con.execute(sql, args)
    names = [d[0] for d in cur.description]
    for r in cur:
        yield dict(zip(names, r))


def one(con, sql, args=()):
    return con.execute(sql, args).fetchone()[0]


def names(con, kind):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type=?", (kind,))}


def probe_guards(con, rep):
    """Run the database's own schema in memory and prove the guards still fire."""
    mem = sqlite3.connect(":memory:")
    try:
        for kind in ("table", "index", "view", "trigger"):
            for (sql,) in con.execute("SELECT sql FROM sqlite_master WHERE type=? AND sql IS NOT NULL "
                                      "AND name NOT LIKE 'sqlite_%'", (kind,)):
                mem.execute(sql)
        h, c = "a" * 64, "b" * 40
        base = "INSERT INTO articles(id,url,content_hash,source_id%s) VALUES (%s)"
        link = ("INSERT INTO singapore_mindef_source_records VALUES ('x','https://www.mindef.gov.sg/"
                "news-and-events/latest-releases/x/','2026-12-01','%s','%s','%s','%s','%s','r','sg_mindef',"
                "'official_link_only','t')" % (c, h, h, h, h))
        machine = ("INSERT INTO daily_machine_records VALUES ('%s','%s','%s','%s','%s','" + c + "','r','%s',"
                   "'[]',%d,NULL,'m','p','q','p','%s')")
        setup = ["INSERT INTO sources(id,slug,display_name,base_url,language) VALUES "
                 "(1,'pla_daily','d','u','zh'),(6,'sg_mindef_releases','d','u','en')",
                 "INSERT INTO retired_article_urls VALUES ('%s',50,'pla_daily','2026-10-16','%s')" % (h, h),
                 base % ("", "60,'m','h',6"), link]
        steps = [
            ("retired article id reused", base % ("", "50,'u','h',1"), False),
            ("ordinary article accepted", base % ("", "51,'u','h',1"), True),
            ("duplicate article url", base % ("", "52,'u','h',1"), False),
            ("MINDEF text inserted", base % (",text_original", "61,'v','h',6,'x'"), False),
            ("MINDEF metadata accepted", base % ("", "62,'w','h',6"), True),
            ("MINDEF source deleted", "DELETE FROM sources WHERE id=6", False),
            ("MINDEF source renamed", "UPDATE sources SET slug='z' WHERE id=6", False),
            ("machine record without parent", machine % ("ph_afp_articles", "afp:1", h, h, h, "s", 0, "held"), False),
            ("held MINDEF machine record accepted", machine % ("sg_mindef_releases", "x", h, h, h, "s", 0, "held"), True),
            ("MINDEF release with no MINDEF attribution",
             "UPDATE daily_machine_records SET publication_state='released'", False),
            ("machine record moved off its parent",
             "UPDATE daily_machine_records SET source_identity='gone'", False),
            ("attributed MINDEF release accepted",
             "UPDATE daily_machine_records SET summary='MINDEF said',publication_state='released'", True),
            ("excluded MINDEF speech admitted", link.replace("'x'", "'15aug26-speech'").replace("/x/", "/15aug26-speech/"), False),
            ("unknown publication state", "UPDATE daily_machine_records SET publication_state='public'", False),
            ("unknown run status", "INSERT INTO scrape_runs(status) VALUES ('fine')", False),
            ("wrong official issuer", "UPDATE singapore_mindef_source_records SET official_issuer='x'", False),
        ] + [("MINDEF %s set" % col, "UPDATE articles SET %s='x' WHERE id=60" % col, False) for col in EXPRESSION]
        for sql in setup:
            mem.execute(sql)
        for name, sql, allowed in steps:
            try:
                mem.execute(sql)
                ok = True
            except sqlite3.IntegrityError:
                ok = False
            if ok is not allowed:
                rep.fail("guard-behaviour", name, "accepted" if ok else "refused")
        rep.rule("guard-behaviour", len(steps))
    except sqlite3.Error as exc:
        rep.fail("guard-behaviour", "probe could not run", str(exc))
    finally:
        mem.close()


def single(con, rep):
    got = [r[0] for r in con.execute("PRAGMA integrity_check(3)")]
    if got != ["ok"]:
        raise Invalid("integrity_check: %s" % got)
    have = names(con, "table")
    for t in TABLES:
        if t not in have:
            rep.fail("table-present", t)
    rep.rule("table-present", len(TABLES))
    if "table-present" in rep.bad:
        return False
    for t in TRIGGERS:
        if t not in names(con, "trigger"):
            rep.fail("trigger-present", t)
    rep.rule("trigger-present", len(TRIGGERS))
    extra = sorted(have - set(TABLES) - {"sqlite_sequence", "sqlite_stat1", "sqlite_stat4"})
    if extra:
        rep.notes.append("tables with no rule here, review by hand: " + ", ".join(extra))
    for v in con.execute("PRAGMA foreign_key_check"):
        rep.fail("foreign-key", "%s:%s" % (v[0], v[1]), "parent %s" % v[2])
    rep.rule("foreign-key", 1)
    probe_guards(con, rep)
    for t in ("articles", "sources", "desks", "institutions", "scrape_runs", "retired_article_urls",
              "regional_official_source_links", "schema_migrations"):
        n = one(con, "SELECT COUNT(*) FROM " + t)
        rep.rule("not-empty", 1)
        if not n:
            rep.fail("not-empty", t)

    retired = {r[0]: r[1] for r in con.execute("SELECT original_article_id,url_sha256 FROM retired_article_urls")}
    hashes = set(retired.values())
    n = held_hash = edited = 0
    for a in rows(con, "SELECT a.*, s.slug, s.desk_id FROM articles a LEFT JOIN sources s ON s.id=a.source_id"):
        n += 1
        i = a["id"]
        if a["slug"] is None:
            rep.fail("source-attribution", i, "source_id %s" % a["source_id"])
        if i in retired or sha(a["url"]) in hashes:
            rep.fail("retired-stays-retired", i, a["url"])
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", a["published_date"] or ""):
            rep.fail("published-date", i, a["published_date"])
        text, title = a["text_original"], a["title_original"]
        if text is not None:
            # Korea rows hash the exact original; other desks hash title and text.
            if a["content_hash"] not in (sha(norm(title) + "\n" + norm(text)), sha(text)):
                if a["content_hash"] == sha(norm(title) + "\n\n" + a["url"]):
                    held_hash += 1
                else:
                    rep.fail("content-hash", i, a["slug"])
        elif a["slug"] != "sg_mindef_releases" and not (a["slug"] or "").startswith("vn_"):
            rep.fail("original-present", i, a["slug"])
        if a["analyzed_at"] is not None:
            if a["passed_relevance"] != 1:
                rep.fail("decision-consistent", i, "analysed but passed_relevance=%s" % a["passed_relevance"])
            if a["slug"] != "sg_mindef_releases" and not (a["summary_english"] and a["model_id"]):
                rep.fail("decision-consistent", i, "analysed without summary or model")
        elif a["is_significant"] or a["passed_relevance"] == 1:
            rep.fail("decision-consistent", i, "accepted or significant but not analysed")
        if a["passed_relevance"] not in (None, 0, 1) or (
                a["passed_relevance"] is not None and a["relevance_score"] is None):
            rep.fail("decision-consistent", i, "decision without a score")
        # A sweep may set a state without an attempt; an observed failure is counted.
        if (a["processing_last_failed_at"] is None) != (a["processing_attempts"] is None) or (
                a["processing_first_failed_at"] is None and a["processing_attempts"] is not None):
            rep.fail("attempts-recorded", i, "attempt count and failure times disagree")
        if a["title_translation_source_sha256"] is not None:
            if a["title_translation_source_sha256"] != sha(title):
                rep.fail("title-receipt", i, "receipt is for another original")
            edited += a["title_translation_value_sha256"] != sha(a["title_english"])
        if a["slug"] == "sg_mindef_releases":
            for col in EXPRESSION:
                if a[col] is not None:
                    rep.fail("mindef-withheld", i, col)
    for name in ("source-attribution", "retired-stays-retired", "published-date", "content-hash",
                 "original-present", "decision-consistent", "attempts-recorded", "title-receipt",
                 "mindef-withheld"):
        rep.rule(name, n)
    rep.notes.append("%d held-body hashes; %d English titles edited after their receipt" % (held_hash, edited))

    def none(name, sql, population):
        rep.rule(name, one(con, population))
        for r in con.execute(sql):
            rep.fail(name, r[0], " ".join(str(x) for x in r[1:]))
    none("attribution-chain", "SELECT s.slug,s.desk_id,s.institution_id FROM sources s LEFT JOIN institutions i "
         "USING(institution_id) LEFT JOIN desks d ON d.desk_id=s.desk_id WHERE d.desk_id IS NULL OR "
         "i.institution_id IS NULL OR i.desk_id IS NOT s.desk_id", "SELECT COUNT(*) FROM sources")
    none("mindef-bound", "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id LEFT JOIN "
         "mindef_private_record_bindings b ON b.article_id=a.id WHERE s.slug='sg_mindef_releases' AND "
         "b.original_content_hash IS NOT a.content_hash", "SELECT COUNT(*) FROM mindef_private_record_bindings")
    none("korea-admitted", "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id LEFT JOIN "
         "korea_corpus_admissions k ON k.article_id=a.id WHERE s.slug='kr_policy_mnd_releases' AND "
         "(k.source_identity IS NULL OR k.canonical_official_url IS NOT a.url OR "
         "k.publisher_posted_date IS NOT a.published_date)", "SELECT COUNT(*) FROM korea_corpus_admissions")
    for r in rows(con, "SELECT a.id,a.text_original t,k.original_text_sha256 h,k.state,k.processing_state p,"
                       "a.analyzed_at z,a.passed_relevance d FROM korea_corpus_admissions k JOIN articles a ON a.id=k.article_id"):
        rep.rule("korea-text-bound", 1)
        if sha(r["t"]) != r["h"]:
            rep.fail("korea-text-bound", r["id"], "text differs from the admitted original")
        if r["p"] in ("qa_held", "paused") and r["z"] is not None:
            rep.fail("korea-hold", r["id"], "held machine English is stored as analysed")
        if r["state"] != "admitted" and r["z"] is not None:
            rep.fail("korea-hold", r["id"], "article of a %s admission is analysed" % r["state"])
        rep.rule("korea-hold", 1)
    none("korea-official-record", "SELECT source_identity FROM korea_corpus_admissions WHERE source_identity NOT IN "
         "(SELECT source_identity FROM korea_official_source_records)", "SELECT COUNT(*) FROM korea_corpus_admissions")
    none("vietnam-provenance", "SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id LEFT JOIN "
         "vietnam_article_provenance v ON v.article_id=a.id WHERE s.slug LIKE 'vn\\_%' ESCAPE '\\' AND "
         "(v.source_family IS NOT s.slug OR v.canonical_official_url IS NOT a.url OR "
         "(v.original_withheld=1 AND a.text_original IS NOT NULL) OR "
         "(v.translation_published=0 AND a.text_english IS NOT NULL))", "SELECT COUNT(*) FROM vietnam_article_provenance")
    versions = {}
    for t in ("singapore_mindef_source_records", "japan_jcg_source_records", "uscc_press_source_records"):
        for r in con.execute("SELECT source_identity,metadata_version_sha256,content_sha256,capture_sha256,public_scope FROM " + t):
            versions[(t, r[0])] = r[1:]
    links = {(r[0], r[1]): r[2] for r in con.execute(
        "SELECT source_family,source_identity,metadata_version_sha256 FROM regional_official_source_links")}
    cats = {r[0] for r in con.execute("SELECT slug FROM categories")}
    for m in rows(con, "SELECT * FROM daily_machine_records"):
        rep.rule("machine-evidence", 1)
        key = "%s:%s" % (m["source_family"], m["source_identity"])
        table = PARENT.get(m["source_family"])
        mine = (m["metadata_version_sha256"], m["content_sha256"], m["capture_sha256"])
        if table == "korea_official_source_records":
            continue
        if table:
            p = versions.get((table, m["source_identity"]))
            if p is None or p[:3] != mine or (m["publication_state"] == "released" and p[3] != "official_link_only"):
                rep.fail("machine-evidence", key, "explanation is not bound to its admitted version")
        elif links.get((m["source_family"], m["source_identity"])) != mine[0]:
            rep.fail("machine-evidence", key, "explanation is not bound to its admitted version")
        try:
            if not isinstance(json.loads(m["categories_json"]), list) or not m["summary"].strip():
                raise ValueError
        except ValueError:
            rep.fail("machine-evidence", key, "unreadable categories or empty summary")
    none("original-component", "SELECT o.source_identity FROM daily_record_originals o LEFT JOIN daily_machine_records m "
         "USING(source_family,source_identity) WHERE m.capture_sha256 IS NOT o.capture_sha256",
         "SELECT COUNT(*) FROM daily_record_originals")
    none("document-version-json", "SELECT source_identity FROM official_document_versions WHERE NOT json_valid(metadata_json)",
         "SELECT COUNT(*) FROM official_document_versions")
    for r in con.execute("SELECT id,status,is_failure FROM source_run_results"):
        rep.rule("run-outcome", 1)
        if bool(r[2]) != (r[1] in FAILURES) and (r[1] in FAILURES or r[1].startswith("ok")):
            rep.fail("run-outcome", r[0], "%s stored as is_failure=%s" % (r[1], r[2]))
    ledger = sorted(r[0] for r in con.execute("SELECT version FROM schema_migrations"))
    rep.rule("migration-ledger", len(ledger))
    if ledger != ["%04d" % (n + 1) for n in range(len(ledger))]:
        rep.fail("migration-ledger", "gap", ",".join(ledger))
    return True


def table_rows(con, table, key):
    out = {}
    for r in rows(con, "SELECT * FROM " + q(table)):
        out[tuple(r[k] for k in key)] = r
    return out


def between(old, new, rep):
    """OLD is the accepted earlier generation. NEW must not lose or rewrite it."""
    for t in sorted(names(old, "table") - names(new, "table")):
        rep.fail("schema-kept", t, "table is gone")
    for t in sorted(names(old, "table") & names(new, "table")):
        a = [r[1] for r in old.execute("PRAGMA table_info(%s)" % q(t))]
        b = {r[1] for r in new.execute("PRAGMA table_info(%s)" % q(t))}
        rep.rule("schema-kept", 1)
        for c in a:
            if c not in b:
                rep.fail("schema-kept", "%s.%s" % (t, c), "column is gone")
    for t in sorted(names(old, "trigger") - names(new, "trigger")):
        rep.fail("schema-kept", t, "trigger is gone")
    for t in sorted(names(old, "trigger") & names(new, "trigger")):
        a, b = (one(c, "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (t,)) for c in (old, new))
        if a != b:
            rep.notes.append("trigger %s was redefined; its behaviour was probed above" % t)

    slug = [dict(c.execute("SELECT id,slug FROM sources")) for c in (old, new)]
    dead = [{r[0]: (r[1], r[2]) for r in c.execute(
        "SELECT original_article_id,url_sha256,source_slug FROM retired_article_urls")}
        if "retired_article_urls" in names(c, "table") else {} for c in (old, new)]
    now = {r["id"]: r for r in rows(new, "SELECT * FROM articles")}
    top = max([0] + [r[0] for r in old.execute("SELECT id FROM articles")] + list(dead[0]))
    seen = set()
    for a in rows(old, "SELECT * FROM articles"):
        i = a["id"]
        seen.add(i)
        b = now.get(i)
        source = slug[0].get(a["source_id"])
        rep.rule("article-identity", 1)
        if b is None:
            if dead[1].get(i) != (sha(a["url"]), source):
                rep.fail("article-identity", i, "gone without a matching retirement record: " + a["url"])
            continue
        if b["url"] != a["url"]:
            rep.fail("article-identity", i, "now names %s" % b["url"])
            continue
        if slug[1].get(b["source_id"]) != source:
            rep.fail("article-attribution", i, "%s -> %s" % (source, slug[1].get(b["source_id"])))
        for c in CONTENT:
            if a[c] != b[c]:
                rep.fail("content-changed", "%s.%s" % (i, c))
        if a["passed_relevance"] is not None or a["analyzed_at"] is not None:
            rep.rule("decision-kept", 1)
            for c in ANALYSIS:
                if c in a and a[c] is not None and b[c] is None:
                    rep.fail("decision-lost", "%s.%s" % (i, c))
                elif c in a and a[c] is not None and a[c] != b[c]:
                    rep.fail("decision-changed", "%s.%s" % (i, c))
        for c in ATTEMPTS:
            if a.get(c) and (b[c] or 0) < a[c]:
                # The pipeline forgets failures only when the record succeeds.
                if b[c] is None and c == "processing_attempts" and b["analyzed_at"] and not a["analyzed_at"]:
                    continue
                rep.fail("attempts-cleared", "%s.%s" % (i, c), "%s -> %s" % (a[c], b[c]))
        first = a.get("processing_first_failed_at")
        if first and b["processing_first_failed_at"] != first and not (b["analyzed_at"] and not a["analyzed_at"]):
            rep.fail("attempts-cleared", "%s.processing_first_failed_at" % i)
        if a.get("title_translation_source_sha256") and not b["title_translation_source_sha256"]:
            rep.fail("decision-lost", "%s.title_translation_source_sha256" % i)
    for i in now:
        rep.rule("article-id-fresh", 1)
        if i not in seen and i <= top:
            rep.fail("article-id-fresh", i, "a new record took an id at or below %d" % top)
    decided = "SELECT ac.article_id,ac.category_id FROM article_categories ac"
    after = set(new.execute(decided))
    for pair in old.execute(decided):
        rep.rule("category-kept", 1)
        if tuple(pair) not in after and pair[0] in now:
            rep.fail("category-lost", "%s/%s" % tuple(pair))

    for t, (key, mutable) in KEYED.items():
        if t not in names(old, "table") or t not in names(new, "table"):
            continue
        before, later = table_rows(old, t, key), table_rows(new, t, key)
        rep.rule("rows-kept", len(before))
        for k, a in before.items():
            label = "%s:%s" % (t, "|".join(str(x) for x in k))
            b = later.get(k)
            if b is None:
                hard = not mutable or t in ("daily_machine_records", "korea_corpus_admissions", "sources")
                rep.fail("evidence-lost" if hard else "row-removed", label)
                continue
            changed = [c for c in a if c in b and a[c] != b[c]]
            if not changed:
                continue
            if not mutable:
                rep.fail("evidence-rewritten", label, ",".join(changed))
                continue
            for c in changed:
                if c in FROZEN and a[c] is not None and t != "desks":
                    rep.fail("attribution-changed", label + "." + c, "%s -> %s" % (a[c], b[c]))
                elif c in ("processing_attempts", "summary_attempts") and (b[c] or 0) < (a[c] or 0):
                    rep.fail("attempts-cleared", label + "." + c, "%s -> %s" % (a[c], b[c]))
                elif c in ("publication_state", "public_scope", "state"):
                    released = ("released", "official_link_only", "admitted")
                    rep.fail("released-withdrawn" if a[c] in released else "held-released",
                             label + "." + c, "%s -> %s" % (a[c], b[c]))
                elif t in ("daily_machine_records", "daily_record_originals"):
                    rep.fail("row-changed", label + "." + c)
    for t, key in (("scrape_runs", ("id",)), ("source_run_results", ("scrape_run_id", "source_slug"))):
        if t not in names(old, "table"):
            continue
        before, later = table_rows(old, t, key), table_rows(new, t, key)
        rep.rule("runs-kept", len(before))
        for k, a in before.items():
            b = later.get(k)
            label = "%s:%s" % (t, "|".join(str(x) for x in k))
            if b is None:
                rep.fail("evidence-lost", label)
            elif any(a[c] != b.get(c) for c in a if c != "id") and a["status"] != "running":
                rep.fail("run-changed", label)


def facts(con):
    """{(table, natural key): {column: value}} with ids replaced by stable names.

    Article and run numbers may be reassigned when two writers meet, so rows
    are named by URL, slug and run start instead.
    """
    out = {}
    url = dict(con.execute("SELECT id,url FROM articles"))
    slug = dict(con.execute("SELECT id,slug FROM sources"))
    run = dict(con.execute("SELECT id,started_at||'/'||COALESCE(completed_at,'') FROM scrape_runs"))
    for t in sorted(names(con, "table")):
        if t.startswith("sqlite_"):
            continue
        for r in rows(con, "SELECT * FROM " + q(t)):
            if t == "articles":
                r["source"], r["run"] = slug.get(r.pop("source_id")), run.get(r.pop("scrape_run_id"))
                del r["id"]
                key = (r["url"],)
            else:
                if "article_id" in r:
                    r["article"] = url.get(r["article_id"], r["article_id"])
                    del r["article_id"]
                if t == "source_run_results":
                    del r["id"]
                    r["run"] = run.get(r.pop("scrape_run_id"))
                    key = (r["run"], r["source_slug"])
                elif t == "scrape_runs":
                    key = (run[r.pop("id")],)
                elif t in KEYED and KEYED[t][0] != ("article_id",):
                    key = tuple(r[k] for k in KEYED[t][0])
                elif t == "mindef_private_record_bindings":
                    key = (r["article"],)
                else:
                    key = tuple(repr(v) for v in r.values())
            if (t,) + key in out:
                raise Invalid("%s: natural key %r is not unique" % (t, key))
            out[(t,) + key] = r
    for kind in ("table", "index", "trigger", "view"):
        for n in names(con, kind):
            out[("schema", kind, n)] = {}
    return out


def carried(base, writer, result):
    """Changes WRITER made relative to BASE that RESULT does not hold."""
    if len({os.path.realpath(p) for p in (base, writer, result)}) != 3:
        raise Invalid("base, writer and result must be three files")
    got = []
    for path in (base, writer, result):
        with opened(path) as con:
            con.text_factory = lambda b: b.decode("utf-8", "surrogateescape")
            got.append(facts(con))
    b, w, r = got
    rep, changes = Report(), 0
    for k in set(b) | set(w):
        before, mine, final = b.get(k), w.get(k), r.get(k)
        if before == mine:
            continue
        label = "|".join(str(x) for x in k)[:200]
        if mine is None:
            changes += 1
            if final is not None:
                rep.fail("lost-delete", label)
        elif final is None:
            changes += 1
            rep.fail("lost-insert" if before is None else "lost-update", label)
        else:
            for c in mine:
                if before is None or before.get(c) != mine[c] or c not in before:
                    changes += 1
                    if final.get(c) != mine[c]:
                        rep.fail("lost-insert" if before is None else "lost-update", label + " ." + c)
    if not changes:
        raise Invalid("the writer changed nothing; there was no update to lose")
    rep.rule("carried", changes)
    return rep


def check(new, old=None, accounted=None):
    rep = Report()
    with opened(new) as n:
        n.text_factory = lambda b: b.decode("utf-8", "surrogateescape")
        if single(n, rep) and old:
            if os.path.samefile(str(old), str(new)):
                raise Invalid("both generations are the same file")
            with opened(old) as o:
                o.text_factory = n.text_factory
                if "articles" not in names(o, "table") or not one(o, "SELECT COUNT(*) FROM articles"):
                    raise Invalid("the older generation holds no articles")
                between(o, n, rep)
    used = set()
    for k, e in enumerate(accounted or []):
        name, key = e.get("rule"), str(e.get("key"))
        if name not in ACCOUNTABLE or not str(e.get("reason", "")).strip():
            rep.fail("accounting", "entry %d" % k, "rule cannot be excused, or no reason")
        elif key not in rep.bad.get(name, {}):
            rep.fail("accounting", "entry %d" % k, "excuses nothing: %s %s" % (name, key))
        else:
            used.add((name, key))
    for name, key in used:
        del rep.bad[name][key]
        if not rep.bad[name]:
            del rep.bad[name]
    if used:
        rep.notes.append("%d accounted change(s)" % len(used))
    return rep


# ---------------------------------------------------------------- self-check
T = "DROP TRIGGER IF EXISTS mindef_public_no_expression_update;"
CHINA = "(SELECT max(a.id) FROM articles a JOIN sources s ON s.id=a.source_id WHERE s.slug='pla_daily' AND a.analyzed_at IS NOT NULL)"
SINGLE = [
    ("content-hash", "UPDATE articles SET text_original=text_original||'x' WHERE id=" + CHINA),
    ("original-present", "UPDATE articles SET text_original=NULL WHERE id=" + CHINA),
    ("mindef-withheld", T + "UPDATE articles SET title_english='x' WHERE id=(SELECT min(article_id) FROM mindef_private_record_bindings)"),
    ("trigger-present", "DROP TRIGGER guard_retired_article_id_reuse"),
    ("guard-behaviour", "DROP TRIGGER guard_retired_article_id_reuse; CREATE TRIGGER guard_retired_article_id_reuse AFTER INSERT ON articles BEGIN SELECT 1; END"),
    ("guard-behaviour", "DROP TRIGGER daily_machine_parent_insert; CREATE TRIGGER daily_machine_parent_insert AFTER INSERT ON daily_machine_records BEGIN SELECT 1; END"),
    ("retired-stays-retired", "DROP TRIGGER guard_retired_article_id_reuse; UPDATE articles SET id=(SELECT max(original_article_id) FROM retired_article_urls) WHERE id=(SELECT max(id) FROM articles WHERE analyzed_at IS NULL)"),
    ("table-present", "DROP TABLE shadow_promotions"),
    ("foreign-key", "DELETE FROM categories WHERE id=(SELECT min(category_id) FROM article_categories)"),
    ("source-attribution", "UPDATE articles SET source_id=999 WHERE id=" + CHINA),
    ("attribution-chain", "UPDATE sources SET institution_id=NULL WHERE slug='pla_daily'"),
    ("decision-consistent", "UPDATE articles SET passed_relevance=0 WHERE id=" + CHINA),
    ("decision-consistent", "UPDATE articles SET analyzed_at=NULL WHERE id=" + CHINA),
    ("attempts-recorded", "UPDATE articles SET processing_attempts=NULL WHERE processing_attempts IS NOT NULL"),
    ("mindef-bound", "DELETE FROM mindef_private_record_bindings WHERE article_id=(SELECT min(article_id) FROM mindef_private_record_bindings)"),
    ("korea-admitted", "DELETE FROM korea_corpus_admissions WHERE article_id=(SELECT max(article_id) FROM korea_corpus_admissions)"),
    ("korea-text-bound", "UPDATE korea_corpus_admissions SET original_text_sha256='" + "0" * 64 + "' WHERE article_id=(SELECT max(article_id) FROM korea_corpus_admissions)"),
    ("korea-hold", "UPDATE articles SET analyzed_at='t',passed_relevance=1,relevance_score=1,summary_english='s',model_id='m' WHERE id=(SELECT max(article_id) FROM korea_corpus_admissions WHERE processing_state='qa_held')"),
    ("vietnam-provenance", "UPDATE articles SET text_original='x' WHERE id=(SELECT min(article_id) FROM vietnam_article_provenance)"),
    ("machine-evidence", "UPDATE regional_official_source_links SET metadata_version_sha256='" + "0" * 64 + "' WHERE source_identity=(SELECT min(source_identity) FROM daily_machine_records WHERE source_family='ph_afp_articles')"),
    ("original-component", "UPDATE daily_record_originals SET capture_sha256='x'"),
    ("run-outcome", "UPDATE source_run_results SET is_failure=0 WHERE id=(SELECT max(id) FROM source_run_results WHERE is_failure=1)"),
    ("migration-ledger", "DELETE FROM schema_migrations WHERE version='0022'"),
    ("title-receipt", "UPDATE articles SET title_translation_source_sha256='0' WHERE id=(SELECT max(id) FROM articles WHERE title_translation_source_sha256 IS NOT NULL)"),
    ("not-empty", "DELETE FROM regional_official_source_links"),
]
PAIR = [
    ("article-identity", "DELETE FROM article_categories WHERE article_id=%s; DELETE FROM articles WHERE id=%s" % (CHINA, CHINA)),
    ("article-identity", "UPDATE articles SET url=url||'?x' WHERE id=" + CHINA),
    ("article-attribution", "UPDATE articles SET source_id=2 WHERE id=" + CHINA),
    ("content-changed", "UPDATE articles SET published_date='2026-01-01' WHERE id=" + CHINA),
    ("decision-lost", "UPDATE articles SET text_english=NULL WHERE id=" + CHINA),
    ("decision-changed", "UPDATE articles SET summary_english='x' WHERE id=" + CHINA),
    ("category-lost", "DELETE FROM article_categories WHERE article_id=" + CHINA),
    ("attempts-cleared", "UPDATE articles SET processing_attempts=1 WHERE processing_state='paused'"),
    ("attempts-cleared", "UPDATE articles SET processing_first_failed_at=NULL WHERE processing_state='paused'"),
    ("attempts-cleared", "UPDATE korea_corpus_admissions SET processing_attempts=0"),
    ("article-id-fresh", "INSERT INTO articles(id,url,content_hash,source_id,title_original,text_original,published_date) SELECT "
     "(WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<99999) SELECT min(i) FROM n WHERE i NOT IN "
     "(SELECT id FROM articles) AND i NOT IN (SELECT original_article_id FROM retired_article_urls)),"
     "'u','%s',1,'','','2026-12-01'" % hashlib.sha256(b"\n").hexdigest()),
    ("evidence-lost", "DELETE FROM official_document_versions WHERE rowid=1"),
    ("evidence-lost", "DELETE FROM retired_article_urls WHERE rowid=9"),
    ("evidence-lost", "DELETE FROM source_run_results WHERE id=(SELECT max(id) FROM source_run_results)"),
    ("evidence-rewritten", "UPDATE treasury_official_observations SET verified_link_count=verified_link_count+1"),
    ("evidence-rewritten", "UPDATE shadow_promotions SET captured_at='x'"),
    ("row-removed", "DELETE FROM regional_official_source_links WHERE source_family='jp_mod_news_ja'"),
    ("attribution-changed", "UPDATE korea_official_source_records SET publisher_posted_date='2026-01-01' WHERE rowid=5"),
    ("released-withdrawn", "UPDATE daily_machine_records SET publication_state='held' WHERE source_family='ph_afp_articles'"),
    ("run-changed", "UPDATE scrape_runs SET errors='' WHERE status='degraded'"),
    ("schema-kept", "DROP INDEX idx_articles_published; ALTER TABLE scrape_runs DROP COLUMN errors"),
]


def self_check(real):
    failed, ran = [], 0
    with tempfile.TemporaryDirectory(prefix="inv-self-", dir=os.environ.get("TMPDIR")) as tmp:
        base, bad = os.path.join(tmp, "base.db"), os.path.join(tmp, "bad.db")
        with opened(real) as con:
            con.execute("VACUUM INTO ?", (base,))
        cases = [("clean", None, None, None)] + [(r, x, None, None) for r, x in SINGLE] + [
            (r, x, base, None) for r, x in PAIR] + [
            ("clean", None, base, None),
            ("clean", "UPDATE articles SET summary_english='x' WHERE id=" + CHINA, base, "exact"),
            ("accounting", None, base, [{"rule": "content-changed", "key": "1.x", "reason": "stale"}]),
            ("accounting", "DELETE FROM retired_article_urls WHERE rowid=9", base,
             [{"rule": "evidence-lost", "key": "any", "reason": "may not be excused"}])]
        for want, sql, older, acc in cases:
            ran += 1
            shutil.copyfile(base, bad)
            if sql:
                con = sqlite3.connect(bad)
                con.executescript(sql)
                touched = con.total_changes
                con.commit()
                con.close()
            if acc == "exact":
                got = check(bad, older)
                acc = [{"rule": n, "key": k, "reason": "test"} for n, ks in got.bad.items() for k in ks]
            rep = check(bad, older, acc)
            ok = (not rep.bad) if want == "clean" else want in rep.bad
            if sql and "UPDATE" in sql and not touched:
                ok = False                                  # the plant did nothing
            print("  %-4s %s%s" % ("ok" if ok else "FAIL", "pair " if older else "",
                                   want + ("" if not sql else ": " + sql[:80])))
            if not ok:
                failed.append(want)
                print("       got", {n: list(k.items())[:2] for n, k in rep.bad.items()})
        # Lost updates: a writer's change, a second writer's change, and results.
        w, both = os.path.join(tmp, "w.db"), os.path.join(tmp, "both.db")
        edit = "UPDATE articles SET summary_english='mine' WHERE id=%s;" % CHINA
        add = ("INSERT INTO scrape_runs(id,started_at,completed_at,status) VALUES (90001,'2027-01-01','2027-01-02','completed');"
               "INSERT INTO source_run_results(id,scrape_run_id,source_slug,status) VALUES (90001,90001,'pla_daily','ok');")
        drop = "DELETE FROM regional_official_source_links WHERE source_family='jp_mod_news_ja';"
        for path, sql in ((w, edit + add + drop), (both, edit + add.replace("90001", "80001") + drop)):
            shutil.copyfile(base, path)
            con = sqlite3.connect(path)
            con.executescript(sql)
            con.close()
        trials = [("clean", base, w, both, ""), ("invalid", base, base, both, ""), ("invalid", w, both, base, "same")]
        trials += [(rule, base, w, bad, sql) for rule, sql in (
            ("lost-update", "UPDATE articles SET summary_english='theirs' WHERE id=" + CHINA),
            ("lost-insert", "DELETE FROM source_run_results WHERE id=80001"),
            ("lost-delete", "INSERT INTO regional_official_source_links SELECT * FROM b.regional_official_source_links WHERE source_family='jp_mod_news_ja'"))]
        for want, b, m, f, sql in trials:
            ran += 1
            if f == bad:
                shutil.copyfile(both, bad)
                con = sqlite3.connect(bad)
                con.execute("ATTACH ? AS b", (base,))
                con.executescript(sql)
                con.close()
            if sql == "same":
                shutil.copyfile(both, w)
                b, m, f = both, w, base
            try:
                got = set(carried(b, m, f).bad) or {"clean"}
            except Invalid:
                got = {"invalid"}
            ok = got == {want}
            print("  %-4s carried %s" % ("ok" if ok else "FAIL", want))
            if not ok:
                failed.append(want)
                print("       got", got)
    print("%d of %d self-checks passed" % (ran - len(failed), ran))
    return 1 if failed else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("db")
    p.add_argument("--carried", nargs=2, metavar=("BASE", "WRITER"), help="DB is the RESULT")
    p.add_argument("--older")
    p.add_argument("--accounted")
    p.add_argument("--json")
    p.add_argument("--self-check", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.self_check:
            return self_check(a.db)
        acc = json.loads(Path(a.accounted).read_text("utf-8")) if a.accounted else None
        rep = carried(a.carried[0], a.carried[1], a.db) if a.carried else check(a.db, a.older, acc)
    except (Invalid, ValueError) as exc:
        print("INVALID: %s" % exc)
        return 2
    for n in rep.notes:
        print("note: " + n)
    for name, keys in rep.bad.items():
        print("FAIL %s (%d)" % (name, len(keys)))
        for k in list(keys)[:5]:
            print("     %s %s" % (k, keys[k]))
    print(json.dumps({"pass": not rep.bad, "rules": len(rep.checked), "checks": sum(rep.checked.values()),
                      "violations": sum(len(v) for v in rep.bad.values())}, sort_keys=True))
    if a.json:
        Path(a.json).write_text(json.dumps({"violations": rep.bad, "notes": rep.notes,
                                            "checked": rep.checked}, indent=1), "utf-8")
    return 1 if rep.bad else 0


if __name__ == "__main__":
    sys.exit(main())
