#!/usr/bin/env python3
"""Grow a COPY of the production database to a forecast size with synthetic rows.

    grow_corpus.py SRC OUT --target-mb 128 [--seed 1] [--long-bodies 3]
                   [--next-day OUT2 [--updates 40] [--corrections 2] [--retire 0]]
    grow_corpus.py --self-check SRC

Days are simulated after the last real one, at the source's own 30-day rates
(or --articles-per-day). Every growing table grows: articles with categories,
runs and per-source results, official links of each active family, Korea
admissions with their official records, provenance, machine explanations,
document versions and observations. Non-text columns come from a real recent row
of the same source, so states, holds, nulls and lengths keep their real mix.

Rows go in through ordinary INSERTs with foreign keys, CHECKs and triggers on.
Bodies are cut from that source's own sentences and then altered, so two bodies
are never equal and compress like real ones (the tool measures this and fails
if they do not). --long-bodies adds that many bodies of about 1.5 MB.

--next-day also writes OUT2: OUT plus one more day, decisions on older pending
rows, summary corrections to decided rows and, optionally, a retirement. Its
manifest carries the exact "accounted" list for invariants.py.

The output is SYNTHETIC. It is written beside OUT.manifest.json, never inside a
Git checkout and never under the production file name.
"""
import argparse
import datetime
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zlib
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from compare_db import opened, compare, digest  # noqa: E402

MB = 1024 * 1024
SENTENCE = re.compile(r"[^\u3002\uff01\uff1f\n.!?]+(?:[\u3002\uff01\uff1f\n.!?]+\s*|$)")
WIDE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
# The renderer checks these articles against tracked exhibit files, which a
# synthetic row cannot have; --renderable leaves them out of the growth.
NEEDS_FILES = ("kr_policy_mnd_releases",)
SPREAD, WIDE_EVERY, WORD_EVERY = 30, 34, 16      # tuned so zlib ratios match real bodies
TEXTS = ("text_original", "text_english", "summary_english", "relevance_reasoning",
         "significance_reasoning", "title_original", "title_english")


DECIDED = ("relevance_score", "relevance_reasoning", "passed_relevance", "text_english", "summary_english",
           "analyzed_at", "is_significant", "significance_reasoning", "model_id", "prompt_version")


class Refused(Exception):
    pass


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip()


def dicts(con, sql, args=()):
    cur = con.execute(sql, args)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def insert(con, table, row):
    con.execute('INSERT INTO "%s" (%s) VALUES (%s)' % (
        table, ",".join('"%s"' % c for c in row), ",".join("?" * len(row))), list(row.values()))


class Writer:
    """Varied text of a requested length in the style of one source and column."""

    def __init__(self, rng, samples):
        self.rng, self.pool = rng, []
        for text in samples:
            self.pool.extend(m.group(0) for m in SENTENCE.finditer(text) if len(m.group(0)) > 3)
        joined = "".join(self.pool)
        self.wide = len(WIDE.findall(joined[:20000])) * 4 > len(joined[:20000])
        self.units = ([c for c in joined if WIDE.match(c)] if self.wide
                      else [w for w in joined.split(" ") if w.isalpha()]) or ["x"]
        self.empty = not self.pool

    def text(self, length):
        if self.empty or length <= 0:
            return ""
        rng, out, size = self.rng, [], 0
        u = len(self.units)
        # One body draws on neighbouring sentences, so it keeps a subject and
        # repeats its vocabulary as a real article does.
        n = min(len(self.pool), max(SPREAD, length // 12))
        base = int(rng.random() * (len(self.pool) - n + 1))
        while size < length:
            piece = self.pool[base + int(rng.random() * n)]
            if self.wide:
                chars = list(piece)
                for _ in range(len(chars) // WIDE_EVERY + 1):
                    k = int(rng.random() * len(chars))
                    if WIDE.match(chars[k]):
                        chars[k] = self.units[int(rng.random() * u)]
                piece = "".join(chars)
            else:
                words = piece.split(" ")
                for _ in range(len(words) // WORD_EVERY + 1):
                    k = int(rng.random() * len(words))
                    if words[k].isalpha():
                        words[k] = self.units[int(rng.random() * u)]
                piece = " ".join(words)
            out.append(piece)
            size += len(piece)
        return "".join(out)[:length].strip() or "x"


class Growth:
    def __init__(self, con, seed, per_day=None, renderable=False):
        self.con, self.rng, self.seed = con, random.Random(seed), seed
        self.n = con.execute("SELECT COUNT(*) FROM articles WHERE url LIKE '%syn%'").fetchone()[0] * 7 + seed * 100000
        self.day = datetime.date.fromisoformat(
            con.execute("SELECT max(published_date) FROM articles").fetchone()[0])
        self.start = self.day
        since = (self.day - datetime.timedelta(days=30)).isoformat()
        live, dead = (con.execute(q).fetchone()[0] or 0 for q in (
            "SELECT max(id) FROM articles", "SELECT max(original_article_id) FROM retired_article_urls"))
        self.next_id, self.retired = max(live, dead) + 1, {
            r[0] for r in con.execute("SELECT url_sha256 FROM retired_article_urls")}
        self.recent = dicts(con, "SELECT a.*, s.slug FROM articles a JOIN sources s ON s.id=a.source_id "
                                 "WHERE a.published_date>? AND s.slug!='sg_mindef_releases' AND "
                                 "(s.slug!='kr_policy_mnd_releases' OR a.id IN (SELECT article_id FROM korea_corpus_admissions))", (since,))
        if renderable:
            self.recent = [a for a in self.recent if a["slug"] not in NEEDS_FILES]
        self.articles_rate = per_day or len(self.recent) / 30.0
        self.cats = defaultdict(list)
        for a, c in con.execute("SELECT article_id,category_id FROM article_categories"):
            self.cats[a].append(c)
        self.writers = {}
        for slug in {a["slug"] for a in self.recent}:
            for col in TEXTS:
                self.writers[slug, col] = Writer(self.rng, [r[0] for r in con.execute(
                    "SELECT %s FROM articles a JOIN sources s ON s.id=a.source_id WHERE s.slug=? AND %s!='' "
                    "ORDER BY a.id DESC LIMIT 700" % (col, col), (slug,))])
        self.side = {}

        def side(table, date, where="1"):
            have = dicts(con, "SELECT * FROM %s WHERE %s" % (table, where))
            fresh = [r for r in have if str(r[date])[:10] > since]
            if fresh:
                self.side[table, where] = [fresh, len(fresh) / 30.0, self.rng.random()]
        for fam in ("ph_afp_articles", "id_kemhan_news", "vn_mps_foreign_affairs_vi",
                    "vn_vpcp_official_documents_vi", "jp_mod_news_ja"):
            side("regional_official_source_links", "released_at_utc", "source_family='%s'" % fam)
        side("korea_official_source_records", "released_at_utc", "official_issuer='kr_dapa'")
        side("korea_official_source_records", "released_at_utc", "official_issuer='kr_mnd'")
        side("singapore_mindef_source_records", "publisher_posted_date")
        side("japan_jcg_source_records", "publisher_posted_date")
        side("treasury_official_source_records", "first_observed_utc")
        side("uscc_official_source_records", "first_observed_utc")
        side("bis_authenticated_official_source_records", "first_observed_utc")
        side("official_document_versions", "first_observed_utc")
        self.machine = defaultdict(list)
        for m in dicts(con, "SELECT * FROM daily_machine_records"):
            self.machine[m["source_family"]].append(m)
        self.words = Writer(self.rng, [m["summary"] for ms in self.machine.values() for m in ms])
        self.run = con.execute("SELECT max(id) FROM scrape_runs").fetchone()[0]
        self.runs = dicts(con, "SELECT * FROM scrape_runs WHERE status!='running' ORDER BY id DESC LIMIT 30")
        self.results = {r["id"]: dicts(con, "SELECT * FROM source_run_results WHERE scrape_run_id=?", (r["id"],))
                        for r in self.runs}
        self.korea = {k["article_id"]: k for k in dicts(con, "SELECT * FROM korea_corpus_admissions")}
        self.korea_record = {k["source_identity"]: k for k in dicts(con, "SELECT * FROM korea_official_source_records")}
        self.vietnam = {v["article_id"]: v for v in dicts(con, "SELECT * FROM vietnam_article_provenance")}
        self.observations = {t: dicts(con, "SELECT * FROM %s ORDER BY observed_on_utc DESC LIMIT 10" % t) for t in (
            "treasury_official_observations", "uscc_official_observations", "bis_authenticated_official_observations")}
        self.doc_runs = dicts(con, "SELECT * FROM official_document_collection_runs ORDER BY observed_utc DESC LIMIT 5")
        self.added = defaultdict(int)
        self.first_id = self.next_id

    def hexes(self, row):
        """A new row may not repeat the evidence digests of its template."""
        for k, v in row.items():
            if isinstance(v, str) and re.match(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$", v) and k != "policy_sha256":
                row[k] = "%0*x" % (len(v), self.rng.getrandbits(4 * len(v)))
        return row

    def tick(self):
        self.n += 1
        return self.n

    def stamp(self, like):
        """The simulated day, in the format the template used."""
        if like is None:
            return None
        return self.day.isoformat() + str(like)[10:]

    def put(self, table, row):
        insert(self.con, table, row)
        self.added[table] += 1

    def article(self, t, run, length=None):
        n, slug, a = self.tick(), t["slug"], dict(t)
        old = a.pop("id")
        del a["slug"]
        for col in TEXTS:
            if a[col]:
                want = length if length and col == "text_original" else max(4, int(
                    len(a[col]) * (0.85 + 0.3 * self.rng.random())))
                a[col] = self.writers[slug, col].text(want)
        day = self.day.isoformat()
        a.update(scrape_run_id=run, published_date=day)
        for col in ("scraped_at", "analyzed_at", "processing_first_failed_at", "processing_last_failed_at",
                    "title_translated_at"):
            a[col] = self.stamp(a[col])
        if a["title_translation_source_sha256"]:
            a["title_translation_source_sha256"] = sha(a["title_original"])
            a["title_translation_value_sha256"] = sha(a["title_english"])
        news = "%09d" % (300000000 + n)
        if slug == "kr_policy_mnd_releases":
            a["url"] = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=" + news
            a["content_hash"] = sha(a["text_original"])
        else:
            a["url"] = {"vn_vpcp_official_documents_vi": "https://vanban.chinhphu.vn/?pageid=27160&docid=%d" % (900000 + n),
                        "vn_mps_foreign_affairs_vi": "%s-%d" % (a["url"].rsplit("-", 1)[0], 3000000000 + n)
                        }.get(slug, "%s?syn=%d" % (a["url"], n))
            a["content_hash"] = sha(norm(a["title_original"]) + "\n" + norm(a["text_original"]))
        if sha(a["url"]) in self.retired:
            raise Refused("generated a retired URL")
        new = self.next_id
        self.next_id += 1
        self.put("articles", dict([("id", new)] + list(a.items())))
        for c in self.cats[old]:
            self.put("article_categories", {"article_id": new, "category_id": c})
        if old in self.korea:
            k = dict(self.korea[old])
            r = dict(self.korea_record[k["source_identity"]])
            ident = "korea-policy:" + news
            k = self.hexes(k)
            k.update(source_identity=ident, article_id=new, canonical_official_url=a["url"],
                     publisher_posted_date=day, original_text_sha256=sha(a["text_original"]),
                     first_seen_at_utc=self.stamp(k["first_seen_at_utc"]), updated_at_utc=self.stamp(k["updated_at_utc"]))
            r = self.hexes(r)
            r.update(source_identity=ident, canonical_official_url=a["url"], publisher_posted_date=day,
                     original_text_sha256=k["original_text_sha256"] if r["original_text_sha256"] else None,
                     admitted_at_utc=self.stamp(r["admitted_at_utc"]), released_at_utc=self.stamp(r["released_at_utc"]))
            self.put("korea_official_source_records", r)
            self.put("korea_corpus_admissions", k)
        if old in self.vietnam:
            v = self.hexes(dict(self.vietnam[old]))
            v.update(article_id=new, source_identity="mps-vi:%d" % (3000000000 + n) if "mps" in slug else "vpcp-vi:%d" % (900000 + n), canonical_official_url=a["url"],
                     publisher_posted_date=day, processed_utc=self.stamp(v["processed_utc"]))
            self.put("vietnam_article_provenance", v)
        return new

    def record(self, table, t):
        n, day, r = self.tick(), self.day, self.hexes(dict(t))
        url, fam = r.get("canonical_official_url"), r.get("source_family")
        slash = day.strftime("%Y/%m/%d")
        if fam == "ph_afp_articles":
            r.update(source_identity="afp:%d" % (100000 + n), canonical_official_url="%s-syn%d" % (url.rstrip("/"), n))
        elif fam == "id_kemhan_news":
            path = "/%s/syn%d-%s" % (slash, n, url.rsplit("/", 1)[1])
            r.update(source_identity="kemhan:" + path, canonical_official_url="https://www.kemhan.go.id" + path)
        elif fam == "vn_mps_foreign_affairs_vi":
            r.update(source_identity="mps-vi:%d" % (3000000000 + n),
                     canonical_official_url="%s-%d" % (url.rsplit("-", 1)[0], 3000000000 + n))
        elif table == "treasury_official_source_records":
            r.update(source_identity="us-treasury-press:sb%06d" % (n % 1000000),
                     canonical_official_url="https://home.treasury.gov/news/press-releases/sb%06d" % (n % 1000000))
        elif fam == "jp_mod_news_ja":
            path = "/j/press/news/%ssyn%s.pdf" % (slash, "".join(chr(97 + int(d)) for d in str(n)))
            r.update(source_identity="jp_mod_news_ja:" + path, canonical_official_url="https://www.mod.go.jp" + path)
        elif table == "official_document_versions":
            r.update(source_identity="vpcp-vi:%d" % (900000 + n), first_observed_utc=self.stamp(r["first_observed_utc"]))
        elif fam == "vn_vpcp_official_documents_vi":
            r.update(source_identity="vpcp-vi:%d" % (900000 + n),
                     canonical_official_url="https://vanban.chinhphu.vn/?pageid=27160&docid=%d" % (900000 + n))
        elif table == "korea_official_source_records":
            news = "%09d" % (300000000 + n)
            r.update(source_identity=r["source_identity"].split(":")[0] + ":" + news,
                     canonical_official_url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=" + news)
        elif table == "singapore_mindef_source_records":
            ident = "%s-syn%d" % (day.strftime("%d%b%y").lower().lstrip("0"), n)
            r.update(source_identity=ident, canonical_official_url=
                     "https://www.mindef.gov.sg/news-and-events/latest-releases/%s/" % ident)
        elif table == "japan_jcg_source_records":
            r.update(source_identity="jcg-en:%d" % (100000 + n), canonical_official_url=
                     "https://www.kaiho.mlit.go.jp/e/topics_archive/article%d.html" % (100000 + n))
        else:
            r.update(source_identity="%s-syn%d" % (r["source_identity"], n), canonical_official_url="%s-syn%d" % (url, n))
        for col in ("publisher_posted_date", "released_at_utc", "admitted_at_utc", "first_observed_utc"):
            if r.get(col):
                r[col] = self.stamp(r[col])
        self.put(table, r)
        fam = fam or {"singapore_mindef_source_records": "sg_mindef_releases",
                      "japan_jcg_source_records": "jp_jcg_press_en"}.get(table)
        if self.machine.get(fam) and table != "official_document_versions" and self.rng.random() < 0.35:
            m = self.hexes(dict(self.rng.choice(self.machine[fam])))
            m.update(source_identity=r["source_identity"], metadata_version_sha256=r["metadata_version_sha256"],
                     source_run=r.get("first_seen_run", m["source_run"]))      # summary kept: its attribution is checked
            for col in ("content_sha256", "capture_sha256"):
                m[col] = r.get(col, m[col])
            self.put("daily_machine_records", m)

    def one_day(self, articles=None):
        self.day += datetime.timedelta(days=1)
        t = self.rng.choice(self.runs)
        self.run += 1
        run = dict(t, id=self.run, started_at=self.stamp(t["started_at"]), completed_at=self.stamp(t["completed_at"]))
        count = articles or max(1, int(self.rng.gauss(self.articles_rate, self.articles_rate ** 0.5 * 2)))
        run.update(articles_new=count, articles_scraped=max(count, run["articles_scraped"]))
        self.put("scrape_runs", run)
        for r in self.results[t["id"]]:
            r = dict(r, scrape_run_id=self.run)
            del r["id"]
            self.put("source_run_results", r)
        for _ in range(count):
            self.article(self.rng.choice(self.recent), self.run)
        for (table, _), slot in self.side.items():
            slot[2] += slot[1]
            while slot[2] >= 1:
                slot[2] -= 1
                self.record(table, self.rng.choice(slot[0]))
        for table, have in self.observations.items():
            self.put(table, dict(self.hexes(dict(self.rng.choice(have))), observed_on_utc=self.day.isoformat()))
        if self.doc_runs:
            d = self.hexes(dict(self.rng.choice(self.doc_runs)))
            d.update(source_run="syn-%d" % self.tick(), observed_utc=self.stamp(d["observed_utc"]))
            self.put("official_document_collection_runs", d)


def connect(path):
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=MEMORY")
    con.execute("PRAGMA synchronous=OFF")
    if con.execute("PRAGMA ignore_check_constraints").fetchone()[0]:
        raise Refused("CHECK constraints are off")
    return con


def finish(con):
    if con.execute("PRAGMA foreign_key_check").fetchall():
        raise Refused("foreign keys broken")
    con.execute("PRAGMA journal_mode=DELETE")
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise Refused("integrity_check failed")
    con.close()


def safe_output(path, need_mb, reserve):
    path = Path(path).resolve()
    if path.name == "pla_watch.db":
        raise Refused("refusing the production file name")
    for parent in path.parents:
        if (parent / ".git").exists():
            raise Refused("refusing to write inside a Git checkout: %s" % parent)
    if path.exists():
        raise Refused("%s exists" % path)
    free = shutil.disk_usage(str(path.parent)).free / MB
    if free - need_mb < reserve:
        raise Refused("needs %d MB and must leave %d MB free; %d MB free now" % (need_mb, reserve, free))
    return path


def realism(con, first):
    """Median zlib ratio of synthetic and real bodies, and repeated bodies."""
    out = {}
    for col in ("text_original", "text_english"):
        for slug in ("pla_daily", "global_times_mil", "mod_china"):
            got = []
            for op in ("<", ">="):
                r = sorted(len(zlib.compress(b, 6)) / len(b) for b in (x[0].encode("utf-8") for x in con.execute(
                    "SELECT a.%s FROM articles a JOIN sources s ON s.id=a.source_id WHERE s.slug=? AND a.id%s? AND "
                    "length(a.%s) BETWEEN 600 AND 20000 ORDER BY a.id DESC LIMIT 300" % (col, op, col), (slug, first))))
                got.append(r[len(r) // 2] if len(r) >= 40 else None)      # fewer is noise
            out["%s.%s" % (slug, col)] = got
    n, d = con.execute("SELECT COUNT(text_original),COUNT(DISTINCT text_original) FROM articles "
                       "WHERE id>=? AND length(text_original)>200", (first,)).fetchone()
    if n != d:
        raise Refused("%d repeated synthetic bodies" % (n - d))
    for k, (real, made) in out.items():
        if real and made and abs(made / real - 1) > 0.15:
            raise Refused("synthetic %s compresses to %.3f, real to %.3f" % (k, made, real))
    return out


def grow(src, out, target_mb, seed=1, per_day=None, long_bodies=0, next_day=None, updates=40,
         corrections=2, retire=0, reserve=1200, renderable=False):
    began = time.time()
    out = safe_output(out, target_mb * (2 if next_day else 1), reserve)
    with opened(src) as con:
        con.execute("VACUUM INTO ?", (str(out),))
    con = connect(out)
    g = Growth(con, seed, per_day, renderable)
    size = lambda: con.execute("PRAGMA page_count").fetchone()[0] * con.execute("PRAGMA page_size").fetchone()[0]
    before = size()
    if before >= target_mb * MB:
        raise Refused("the source is already %.1f MB" % (before / MB))
    long_ids = []
    while size() < target_mb * MB:
        g.one_day()
        if len(long_ids) < long_bodies:
            t = next(a for a in reversed(g.recent) if a["slug"] == "pla_daily")
            long_ids.append(g.article(t, g.run, length=500000))
    # Leave the newest rows undecided in OUT; the next day decides them.
    later = dicts(con, "SELECT a.id,%s FROM articles a JOIN sources s ON s.id=a.source_id WHERE s.desk_id='china' AND "
                       "a.id>=? AND a.passed_relevance IS NOT NULL AND a.processing_attempts IS NULL ORDER BY a.id DESC LIMIT ?"
                  % ",".join(DECIDED), (g.first_id, updates)) if next_day else []
    for r in later:
        con.execute("UPDATE articles SET %s WHERE id=?" % ",".join(
            "%s=%s" % (c, "0" if c == "is_significant" else "NULL") for c in DECIDED), (r["id"],))
        r["cats"] = [c[0] for c in con.execute("SELECT category_id FROM article_categories WHERE article_id=?", (r["id"],))]
        con.execute("DELETE FROM article_categories WHERE article_id=?", (r["id"],))
    con.commit()
    if next_day and len(later) < updates:
        raise Refused("only %d rows to decide on the next day" % len(later))
    facts = {"synthetic": True, "source": str(src), "source_sha256": hashlib.sha256(Path(src).read_bytes()).hexdigest(),
             "seed": seed, "target_mb": target_mb, "size_bytes": size(), "days": (g.day - g.start).days,
             "first_day": g.start.isoformat(), "last_day": g.day.isoformat(), "articles_per_day": round(g.articles_rate, 1),
             "first_synthetic_id": g.first_id, "last_synthetic_id": g.next_id - 1, "long_body_ids": long_ids,
             "rows_added": dict(g.added), "zlib_ratio_real_vs_synthetic": realism(con, g.first_id)}
    finish(con)
    if next_day:
        second = safe_output(next_day, target_mb, reserve)
        shutil.copyfile(str(out), str(second))
        con = connect(second)
        g.con, g.added = con, defaultdict(int)
        g.one_day()
        for r in later:
            con.execute("UPDATE articles SET %s WHERE id=?" % ",".join(c + "=?" for c in DECIDED),
                        [r[c] for c in DECIDED] + [r["id"]])
            con.executemany("INSERT INTO article_categories VALUES (?,?)", [(r["id"], c) for c in r["cats"]])
        accounted = []
        for (i,) in con.execute("SELECT a.id FROM articles a JOIN sources s ON s.id=a.source_id WHERE a.analyzed_at IS NOT NULL "
                                "AND s.slug='pla_daily' ORDER BY a.id LIMIT ?", (corrections,)).fetchall():
            con.execute("UPDATE articles SET summary_english=? WHERE id=?", (g.words.text(300), i))
            accounted.append({"rule": "decision-changed", "key": "%d.summary_english" % i, "reason": "simulated correction"})
        gone = con.execute("SELECT a.id,a.url,s.slug FROM articles a JOIN sources s ON s.id=a.source_id WHERE a.id>=? AND "
                           "s.slug='pla_daily' ORDER BY a.id LIMIT ?", (g.first_id, retire)).fetchall()
        for i, url, slug in gone:
            con.execute("DELETE FROM articles WHERE id=?", (i,))
            insert(con, "retired_article_urls", {"url_sha256": sha(url), "original_article_id": i, "source_slug": slug,
                   "retired_at": g.day.isoformat(), "selection_sha256": sha("simulated retirement")})
        con.commit()
        facts["next_day"] = {"path": str(second), "rows_added": dict(g.added), "decisions": len(later),
                             "corrections": len(accounted), "retired": len(gone), "accounted": accounted, "size_bytes": size()}
        finish(con)
    facts["seconds"] = round(time.time() - began, 1)
    Path(str(out) + ".manifest.json").write_text(json.dumps(facts, indent=1) + "\n", "utf-8")
    return facts


def self_check(src):
    import invariants
    failed, ran = [], [0]

    def expect(name, ok, got=""):
        ran[0] += 1
        print("  %-4s %s %s" % ("ok" if ok else "FAIL", name, "" if ok else got))
        if not ok:
            failed.append(name)

    def refuses(f):
        try:
            f()
        except (Refused, sqlite3.IntegrityError):
            return True
        return False
    with tempfile.TemporaryDirectory(prefix="grow-self-") as tmp:
        p = lambda n: os.path.join(tmp, n)
        base = os.path.getsize(src) / MB
        facts = grow(src, p("a.db"), base + 5, seed=3, long_bodies=1, next_day=p("b.db"), retire=5)
        expect("reaches the target size", os.path.getsize(p("a.db")) >= (base + 5) * MB - 4096)
        diffs, _, _ = compare(src, p("a.db"), rowids="order")
        expect("no original row, type or object changed",
               diffs and all(d["kind"] == "row" and d["old"] == "absent" or d["kind"] == "row_order" for d in diffs),
               [d for d in diffs if d["old"] != "absent"][:3])
        grown = {t for t, n in facts["rows_added"].items() if n}
        expect("grows %d tables" % len(grown), len(grown) >= 14, sorted(grown))
        rep = invariants.check(p("a.db"), src)
        expect("grown corpus satisfies every invariant", not rep.bad, {k: list(v.items())[:2] for k, v in rep.bad.items()})
        nd = facts["next_day"]
        rep = invariants.check(p("b.db"), p("a.db"), nd["accounted"])
        expect("next day satisfies them with its accounted list", not rep.bad and nd["corrections"] == 2 and nd["retired"] == 5
               and nd["decisions"] == 40,
               {k: list(v.items())[:2] for k, v in rep.bad.items()})
        rep = invariants.check(p("b.db"), p("a.db"))
        expect("corrections without the list are reported", set(rep.bad) == {"decision-changed"}, list(rep.bad))
        con = connect(p("b.db"))
        g = Growth(con, 9)
        g.day += datetime.timedelta(days=1)
        g.next_id = con.execute("SELECT max(original_article_id) FROM retired_article_urls").fetchone()[0]
        expect("a reused retired id is refused", refuses(lambda: g.article(g.recent[0], g.run)))
        expect("an orphan category is refused", refuses(
            lambda: insert(con, "article_categories", {"article_id": 1, "category_id": 1})))
        expect("a bad official link is refused", refuses(
            lambda: con.execute("UPDATE regional_official_source_links SET official_publisher='x'")))
        expect("MINDEF text is refused", refuses(
            lambda: con.execute("UPDATE articles SET summary_english='x' WHERE source_id=6")))
        con.close()
        os.remove(p("b.db"))
        grow(src, p("c.db"), base + 1, seed=4)
        grow(src, p("d.db"), base + 1, seed=4)
        grow(src, p("e.db"), base + 1, seed=5)
        c, d, e = (digest(p(n))["articles"] for n in ("c.db", "d.db", "e.db"))
        expect("same seed, same corpus", c == d)
        expect("another seed, another corpus", c != e)
        expect("an existing output is refused", refuses(lambda: grow(src, p("c.db"), base + 1)))
        expect("the production name is refused", refuses(lambda: grow(src, p("pla_watch.db"), base + 1)))
        os.mkdir(p("repo"))
        os.mkdir(p("repo/.git"))
        expect("a Git checkout is refused", refuses(lambda: grow(src, p("repo/x.db"), base + 1)))
        expect("a full disk is refused first", refuses(lambda: grow(src, p("z.db"), 10 ** 9)))
        print("       ratios", {k: [round(x, 3) if x else None for x in v] for k, v in facts["zlib_ratio_real_vs_synthetic"].items()})
    print("%d of %d self-checks passed" % (ran[0] - len(failed), ran[0]))
    return 1 if failed else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("src")
    p.add_argument("out", nargs="?")
    p.add_argument("--target-mb", type=float, default=128, help="MiB, the unit of GitHub's 100 MiB block")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--articles-per-day", type=float)
    p.add_argument("--long-bodies", type=int, default=0)
    p.add_argument("--next-day")
    p.add_argument("--updates", type=int, default=40)
    p.add_argument("--corrections", type=int, default=2)
    p.add_argument("--retire", type=int, default=0)
    p.add_argument("--reserve-mb", type=int, default=1200, help="free disk to leave (default 1200)")
    p.add_argument("--renderable", action="store_true", help="omit articles that need tracked exhibit files")
    p.add_argument("--self-check", action="store_true")
    a = p.parse_args(argv)
    if a.self_check:
        return self_check(a.src)
    if not a.out:
        p.error("an output path is needed")
    try:
        facts = grow(a.src, a.out, a.target_mb, a.seed, a.articles_per_day, a.long_bodies, a.next_day,
                     a.updates, a.corrections, a.retire, a.reserve_mb, a.renderable)
    except Refused as exc:
        print("REFUSED: %s" % exc)
        return 2
    facts.get("next_day", {}).pop("accounted", None)
    print(json.dumps(facts, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
