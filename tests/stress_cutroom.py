"""Optional synthetic pipeline benchmark. Run from the repository root."""
import json
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import media
import project
import render
import timeline
import workflow


def run(root):
    src, folder = root / "sources", root / ".cutroom"
    src.mkdir()
    folder.mkdir()
    media.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x90:r=25:d=4",
              "-threads", "1", src/"still%03d.png")
    for fps in (24, 30, 60):
        media.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=160x90:r={fps}:d=2",
                  "-c:v", "libx264", "-threads", "1", src/f"{fps}.mp4")
    shutil.copyfile(src/"24.mp4",src/"duplicate.mp4")
    p = project.new("synthetic stress")
    stats = {}
    def save():
        project.save(folder/"state.json",p)
    started = time.monotonic()
    project.scan(p,src,folder,save)
    stats["scan_seconds"] = time.monotonic()-started
    stats["unique"] = len(p["assets"])
    assert stats["unique"] == 103 and not p["issues"]
    videos = []
    for key, asset in p["assets"].items():
        note = project.note(p,key,0,None,"synthetic","observation")
        if asset["kind"] == "video":
            videos.append(key)
    project.propose(p,dict(idea="test",rhythm="test",sound="silent",
                           shots=[dict(note=note["id"], reason="test")]))
    project.decide(p,1,"approve","synthetic only",None)
    options = dict(mode="sheet", start=0, end=1, count=3)
    def sheet():
        return project.inspect(p,folder,videos[0],options,save)
    hit = sheet()
    assert sheet()["reused"]
    Path(hit["file"]).write_bytes(b"incomplete")
    assert not sheet()["reused"]
    stats["cache_bytes"] = project.clean(p,folder,0,True)["bytes_before"]
    assert not sheet()["reused"]
    clips = [dict(id=str(i),asset=videos[i%3],start={"clip":str(i-1),"edge":"end"} if i else 0,
                  duration=.5) for i in range(3000)]
    draft = dict(revision=1,width=320,height=180,fps="30000/1001",clips=clips.copy())
    random.Random(42).shuffle(draft["clips"])
    started = time.monotonic()
    plan = timeline.compile_plan(p,draft)
    stats["compile_seconds"] = time.monotonic()-started
    stats["planned_frames"] = plan["frames"]
    assert all(c["first"] == round(int(c["id"])*15000/1001) for c in plan["clips"])
    draft["clips"] = clips[:60]
    started = time.monotonic()
    out = render.execute(p,folder,draft,False,save)
    stats["render_seconds"] = time.monotonic()-started
    stats["rendered_frames"] = out["frames"]
    assert out["frames"] == 899
    check = workflow.technical(out["file"],timeline.compile_plan(p,draft))
    assert not check["black"]
    stats["warnings"] = check["warnings"]
    stats["working_bytes"] = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    if sys.platform.startswith("linux"):
        import resource
        stats["max_child_rss_kib"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        stats["python_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return stats


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)),indent=2))
