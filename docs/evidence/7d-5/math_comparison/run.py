import hashlib,json,os,pathlib,shutil,subprocess,tarfile,sys,tempfile
ROOT=pathlib.Path.cwd().resolve()
SOURCE=pathlib.Path(sys.argv[1]).resolve()
BASE=pathlib.Path(tempfile.mkdtemp(prefix='7d5-math-results-')).resolve()
shutil.copy2(SOURCE/'experiment.py',BASE/'experiment.py')
shutil.copy2(SOURCE/'run.py',BASE/'run.py')
print('EXPERIMENT_ROOT',BASE,flush=True)
HEAD="4fa46d2014c03830839c6b6578f5f2d511784216"
def git(*a): return subprocess.check_output(["git",*a],cwd=ROOT).decode().strip()
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def status():return git("status","--porcelain=v1","-uall")
def dump(p,o):p.write_text(json.dumps(o,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
def files():
    return sorted(str(p.relative_to(ROOT)) for p in (ROOT/"output").rglob("*") if p.is_file())
def snap():
    tracked=git("ls-files","src","tests").splitlines()
    return {"head":git("rev-parse","HEAD"),"remote_tracking":git("rev-parse","origin/task/7d-5"),
            "master":git("rev-parse","master"),"status":status(),
            "inputs":{p:sha(ROOT/p) for p in [*tracked,*files()]}}
assert not BASE.is_relative_to(ROOT)
assert git("branch","--show-current")=="task/7d-5"
before=snap()
assert before["head"]==before["remote_tracking"]==HEAD
assert not git("status","--porcelain=v1","-uno")
assert before["inputs"][str(pathlib.Path("output/dynamics_playground.blend"))]=="c6d7a1f4c3b3535a177bf8d2544ba594e6a08bb2f69aeee9b3226d4dd11ae632"
archive=BASE/"frozen.tar"
subprocess.run(["git","archive","--format=tar",f"--output={archive}",HEAD],cwd=ROOT,check=True)
exe=r"C:\Program Files\Blender Foundation\Blender 5.1\blender.exe"
for group in ("A","B"):
    folder=BASE/group
    folder.mkdir()
    work=folder/"repo"
    work.mkdir()
    with tarfile.open(archive) as f:f.extractall(work,filter="data")
    shutil.copytree(ROOT/"output",work/"output",dirs_exist_ok=True,copy_function=shutil.copy2)
    assert all(sha(work/p)==before["inputs"][p] and not (work/p).samefile(ROOT/p) and not (work/p).is_symlink() for p in files())
    entry=work/"experiment.py"
    source=(BASE/"experiment.py").read_text(encoding="utf8")
    entry.write_text("import sys\nfrom pathlib import Path\nsys.path.insert(0,str(Path(__file__).resolve().parent))\n"+source,encoding="utf8")
    argv=[exe,"--background","--factory-startup","--python-exit-code","1","--python",str(entry),"--",group,str(folder)]
    env=os.environ.copy()
    env.pop("PYTHONPATH",None)
    env.update(PYTHONDONTWRITEBYTECODE="1",GIT_OPTIONAL_LOCKS="0",TEMP=str(folder),TMP=str(folder))
    dump(folder/"command.json",{"argv":argv,"cwd":str(work),"head":HEAD,"asset_hash":sha(work/"output/dynamics_playground.blend"),
                                "environment":{"PYTHONDONTWRITEBYTECODE":"1","PYTHONPATH":None}})
    print("START",group,flush=True)
    with (folder/"stdout.log").open("wb") as o,(folder/"stderr.log").open("wb") as e:
        p=subprocess.run(argv,cwd=work,env=env,stdout=o,stderr=e,creationflags=subprocess.CREATE_NO_WINDOW)
    (folder/"exitcode.txt").write_text(str(p.returncode)+"\n",encoding="ascii")
    print("DONE",group,p.returncode,flush=True)
archive.unlink()
after=snap()
dump(BASE/"integrity.json",{"original_worktree_unchanged":before==after,"original_input_count":len(before["inputs"]),
                            "original_status_before":before["status"],"original_status_after":after["status"],
                            "changed_inputs":[p for p in before["inputs"] if before["inputs"][p]!=after["inputs"].get(p)],
                            "original_head":before["head"],"final_head":after["head"],"master":after["master"]})
