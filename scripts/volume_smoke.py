"""Exercise verified transfer and undo between two user-supplied test volumes."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import episode_matcher as em
import operations


def check(first, second):
    with tempfile.TemporaryDirectory(dir=first) as a, tempfile.TemporaryDirectory(dir=second) as b:
        source, target = Path(a).resolve(), Path(b).resolve()
        assert source.stat().st_dev != target.stat().st_dev
        movie = source/"title.mkv"
        movie.write_bytes(bytes(range(256))*4096)
        sidecar = source/"title.en.srt"
        sidecar.write_bytes(b"test")
        before = [operations.full_hash(p) for p in (movie,sidecar)]
        meta = dict(show="Mock",season=1,episodes=[dict(episode=1,title="Test")])
        row = dict(id=1,source=str(movie),fingerprint=em.fingerprint(movie),
                   status="high",candidates=[dict(episode=1,score=.93)])
        plan = dict(version=em.VERSION,metadata=meta,input=str(source),output=str(target),rows=[row])
        request = dict(plan=str(source/"rename-plan.json"),selection={"1":1},sidecars=True)
        try:
            operations.preview(plan,request)
        except ValueError:
            pass
        else:
            raise AssertionError("Transfer must be opt-in")
        actions=operations.preview(plan,dict(request,transfer=True))
        assert len(actions)==2 and all(item["copy"] for item in actions)
        journal=Path(operations.apply(actions,operations.digest(actions),source))
        assert not movie.exists() and not sidecar.exists()
        assert [operations.full_hash(Path(item["destination"])) for item in actions]==before
        undo=operations.reverse(journal)
        operations.apply(undo,operations.digest(undo),source,True)
        assert [operations.full_hash(p) for p in (movie,sidecar)]==before
        print("Cross-volume transfer, subtitle and undo passed")


if __name__=="__main__":
    check(*sys.argv[1:])
