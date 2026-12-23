"""Scratch measurement of the stored corpus at forecast sizes. Never merged."""
import json, os, re, resource, shutil, statistics, subprocess, sys, time
from pathlib import Path
ROOT, OUT = Path.cwd(), Path(os.environ["RUNNER_TEMP"]) / "scale"
PY, TOOLS, MB = sys.executable, ROOT / "scale", 1024 * 1024
CC = [PY, "scripts/corpus_commit.py"]
failed = []

def run(args, cwd=ROOT, ok=(0,), quiet=False, **kw):
    began = time.time()
    p = subprocess.run([str(a) for a in args], cwd=str(cwd), text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, **kw)
    took = time.time() - began
    if not quiet or p.returncode not in ok:
        print("$", " ".join(str(a) for a in args)[:150], "-> exit", p.returncode, "%.1fs" % took)
        print("\n".join("    " + l[:220] for l in p.stdout.strip().splitlines()[-6:]))
    if p.returncode not in ok:
        failed.append(" ".join(str(a) for a in args)[:150])
    return p.stdout, took

def rss(args, cwd):
    out, took = run(["/usr/bin/time", "-v", *args], cwd, quiet=True)
    kb = int(re.search(r"Maximum resident set size \(kbytes\): (\d+)", out).group(1))
    return took, kb / 1024

def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=str(cwd), check=True, stdout=subprocess.PIPE).stdout

def clone(name, db, retire=0):
    """A repository of the code, with `db` packed by the documented command."""
    work, bare = OUT / name, OUT / (name + ".git")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    for n in ("core", "scripts", "migrations", "processing", "storage", "config", "analysis", "corpus"):
        if (ROOT / n).exists():
            shutil.copytree(ROOT / n, work / n)
    for n in (".gitignore", ".gitattributes"):
        shutil.copy(ROOT / n, work)
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("gc.auto", "0")):
        git("config", k, v, cwd=work)
    git("remote", "add", "origin", str(bare), cwd=work)
    git("add", "-A", cwd=work); git("commit", "-qm", "current", cwd=work)
    if db is None:
        run([*CC, "open"], work)
    else:
        put(work, db)
    git("push", "-q", "origin", "main", cwd=work)
    return work

def put(work, db, allow=()):
    run([*CC, "open"], work, quiet=True)
    shutil.copyfile(db, work / "pla_watch.db")
    before = {l.split()[0] for l in objects(work)}
    out, took = run([*CC, "pack", *sum((["--allow", a] for a in allow), [])], work)
    git("add", "-A", "corpus", cwd=work); git("commit", "-qm", "data", cwd=work)
    new = [l for l in objects(work) if l.split()[0] not in before]
    loose = sum(int(l.split()[2]) for l in new)
    thin = subprocess.run("printf 'HEAD\n^HEAD~1\n' | git pack-objects --thin --revs --stdout -q | wc -c",
                          shell=True, cwd=str(work), stdout=subprocess.PIPE, text=True).stdout
    return dict(pack_s=round(took, 1), new_objects_mb=round(loose / 1e6, 2), thin_push_mb=round(int(thin) / 1e6, 2))

def objects(work):
    ids = git("rev-list", "--objects", "HEAD", cwd=work).split(b"\n")
    out = subprocess.run(["git", "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
                         cwd=str(work), stdout=subprocess.PIPE, check=True,
                         input=b"\n".join(i.split()[0] for i in ids if i)).stdout.decode()
    return out.splitlines()

def timings(work, repeat=3):
    result = {}
    def reopen():
        for p in work.glob("pla_watch.db*"): p.unlink()
    for name, args, before in (("open", [*CC, "open"], reopen), ("ensure_when_open", [PY, "-c", "from core.corpus_store import ensure; ensure()"], None),
                               ("unchanged", [*CC, "unchanged"], None), ("verify", [*CC, "verify"], None), ("pack_noop", [*CC, "pack"], None)):
        got = []
        for _ in range(repeat):
            if before: before()
            got.append(rss(args, work))
        result[name] = "%.2fs %.0f MB" % (statistics.median(g[0] for g in got), max(g[1] for g in got))
    # The Daily's own path: save, another writer moves main, land, check.
    con = "import sqlite3;c=sqlite3.connect('pla_watch.db');c.execute(%r);c.commit()"
    other = OUT / (work.name + "-other")
    subprocess.run(["git", "clone", "-q", str(OUT / (work.name + ".git")), str(other)], check=True)
    for k, v in (("user.name", "o"), ("user.email", "o@example.invalid")): git("config", k, v, cwd=other)
    run([PY, "-c", con % "UPDATE articles SET summary_english='run' WHERE id=(SELECT max(id) FROM articles)"], work, quiet=True)
    saved = OUT / (work.name + "-saved")
    result["save"] = "%.2fs %.0f MB" % rss([*CC, "save", "--dir", saved], work)
    run([*CC, "open"], other, quiet=True)
    run([PY, "-c", con % "UPDATE articles SET summary_english='other' WHERE id=(SELECT min(id) FROM articles)"], other, quiet=True)
    run([*CC, "pack"], other, quiet=True)
    git("add", "-A", "corpus", cwd=other); git("commit", "-qm", "other", cwd=other); git("push", "-q", "origin", "HEAD:main", cwd=other)
    result["land"] = "%.2fs %.0f MB" % rss([*CC, "land", "--dir", saved, "--run", "r1"], work)
    git("add", "-A", "corpus", cwd=work); git("commit", "-qm", "run", cwd=work)
    result["check"] = "%.2fs %.0f MB" % rss([*CC, "check", "origin/main"], work)
    shutil.rmtree(other); shutil.rmtree(saved)
    return result

def largest(work):
    return max(int(l.split()[2]) for l in objects(work) if " blob " in l + " ") / MB

def main():
    OUT.mkdir()
    size = sys.argv[1]
    cur = OUT / "cur.db"
    run([*CC, "export", "HEAD", cur])
    print(run([PY, TOOLS / "compare_db.py", "--digest", cur], quiet=True)[0].splitlines()[-1])
    if size == "now":
        work = clone("s0", None)
        crlf = OUT / "crlf"
        subprocess.run(["git", "clone", "-q", "-c", "core.autocrlf=true", str(OUT / "s0.git"), str(crlf)], check=True)
        run([*CC, "open"], crlf); run([*CC, "verify"], crlf)
        run([PY, TOOLS / "compare_db.py", cur, crlf / "pla_watch.db"])
        report = dict(size=size, largest_mib=round(largest(work), 2), **timings(work))
    else:
        s, b = OUT / "s.db", OUT / "sb.db"
        over = size == "520"
        run([PY, TOOLS / "grow_corpus.py", cur, s, "--target-mb", size, "--long-bodies", "3",
             *([] if over else ["--next-day", b, "--updates", "40"])])
        if over:
            work = clone("over", None)
            before = git("rev-parse", "HEAD:corpus", cwd=work)
            shutil.copyfile(s, work / "pla_watch.db")
            out, _ = run([*CC, "pack"], work, ok=(1,))
            clean = not git("status", "--porcelain", "corpus", cwd=work)
            report = dict(size=size, refused="measured limit" in out, corpus_untouched=clean and before == git("rev-parse", "HEAD:corpus", cwd=work))
            if not (report["refused"] and clean): failed.append("limit")
        else:
            work = clone("s", s)
            first = largest(work)
            fresh = OUT / "fresh"
            subprocess.run(["git", "clone", "-q", str(OUT / "s.git"), str(fresh)], check=True)
            run([*CC, "open"], fresh)
            run([PY, TOOLS / "compare_db.py", s, fresh / "pla_watch.db"])
            shutil.rmtree(fresh)
            day = put(work, b)
            run([PY, TOOLS / "compare_db.py", b, work / "pla_watch.db"])
            git("push", "-q", "origin", "main", cwd=work)
            # The same day again, now also retiring 200 rows.
            c = OUT / "sc.db"
            run([PY, TOOLS / "grow_corpus.py", cur, OUT / "s2.db", "--target-mb", size, "--long-bodies", "3",
                 "--next-day", c, "--retire", "200", "--updates", "40"], quiet=True)
            git("reset", "-q", "--hard", "HEAD~1", cwd=work)
            retired = put(work, c, ["retired:200"])
            run([PY, TOOLS / "compare_db.py", c, work / "pla_watch.db"])
            git("reset", "-q", "--hard", "origin/main", cwd=work)
            run([*CC, "open", "--set-aside"], work, quiet=True)
            for f in (s, b, c, OUT / "s2.db"): f.unlink()
            report = dict(size=size, largest_mib=round(first, 2), next_day=day, next_day_with_retirement=retired, **timings(work))
            git("repack", "-adfq", cwd=OUT / "s.git")
            report["packed_mb"] = round(sum(p.stat().st_size for p in (OUT / "s.git/objects/pack").glob("*.pack")) / 1e6, 1)
    print("REPORT", json.dumps(report, indent=1))
    print("FAILED", failed)
    sys.exit(bool(failed))
main()
