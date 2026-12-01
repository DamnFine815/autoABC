#!/usr/bin/env python3
"""Exercise the actual generated shell uninstaller in isolated host fixtures.
Never run a player or write /mnt/ubi_boot; only test path and hardware stubs
are substituted. Actual USB ZIP and reviewed wrapper bytes are checked first.
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_recovery_uninstall as R

INPUTS, ZIP, FIXTURES = map(Path, sys.argv[1:4])
sys.argv = [sys.argv[0]]
with ZipFile(ZIP) as z:
    SCRIPT = z.read(R.SCRIPT).decode()
    assert z.read(R.IDENT) == R.USB_ID
    R.validate_manifest(z, "SHA256SUMS_RELEASE")
    assert z.testzip() is None
DAC = (FIXTURES / "dac").read_bytes()
MKV23 = (FIXTURES / "mkv23").read_bytes()
MKV241 = (FIXTURES / "mkv241").read_bytes()
assert R.digest(DAC) == R.DAC_SHA
assert R.digest(MKV23) == R.MKV23_SHA
assert R.digest(MKV241) == R.MKV241_SHA
with ZipFile(INPUTS / "autoABC-1.1.3-install.zip") as z:
    ADAPTER = {k: z.read("AutoScript/" + k) for k in R.ADAPTERS}
for k, data in ADAPTER.items():
    assert R.digest(data) == R.ADAPTERS[k]

BB = b'#!/bin/sh\ncase "$1" in usleep|sleep|sync) exit 0;; *) exec "$@";; esac\n'
BM = b'original monitor fixture\n'
OVERLAY = b'#!/bin/sh\n# overlay fixture; never executed\n'
ORIG_AUTO = b'#!/bin/sh\n# unrelated user job\n'
SUFFIX = b'# AUTOABC_AUTOSTART_BEGIN_110\nsh /mnt/ubi_boot/autoABC/start.sh >> /mnt/ubi_boot/autoABC/boot.log 2>&1 &\nsh /mnt/ubi_boot/autoABC/uopfree_launch.sh >> /mnt/ubi_boot/autoABC/uopfree.log 2>&1 &\n# AUTOABC_AUTOSTART_END_110\n'
BM_STOCK_SHA = '9e7d885aa8f73c5c47a9a3bcd5dfe1d76faf28585232a9a068bb3116b5eede2f'

def put(path, data, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)

def snapshot(root):
    out = {}
    for p in root.rglob("*"):
        n = str(p.relative_to(root))
        m = p.lstat().st_mode
        if p.is_symlink():
            out[n] = ("link", os.readlink(p))
        elif p.is_dir():
            out[n] = ("dir", stat.S_IMODE(m))
        elif p.is_file():
            out[n] = (p.read_bytes(), stat.S_IMODE(m))
    return out

class Fixture:
    def __init__(self, path, version, mode, chain, mkv=MKV23):
        self.root = path
        self.u = path / "ubi_boot"
        self.usb = path / "sd1"
        self.tmp = path / "tmp"
        self.proc = path / "proc"
        self.d = self.u / "autoABC"
        self.dac = self.u / "oppo-dac71"
        self.mkv = self.u / "oppo-dv-mkv"
        self.tmp.mkdir()
        self.proc.mkdir()
        (self.usb / "AutoScript").mkdir(parents=True)
        self.script = path / "run.sh"
        self.result = self.usb / "autoABC-uninstall-result.txt"
        self.log = self.usb / "autoABC-uninstall.log"
        self.mode = mode
        for n, b in {"BUILD_ID":(version+"\n").encode(), "INSTALL_MODE":(mode+"\n").encode()}.items():
            put(self.d/n, b, 0o644)
        put(self.d/"bin/busybox", BB)
        put(self.d/"stop.sh", ('#!/bin/sh\n: > "'+str(self.tmp/"stopped")+'"\nexit 0\n').encode())
        put(self.d/"unrelated-runtime", b"only autoABC owns this")
        put(self.u/"APDA/userfile", b"preserve", 0o644)
        overlay_mode = mode.startswith("OVERLAY")
        combined = mode.startswith("OVERLAY_MKV")
        early = "EARLY" in mode
        adapter = ADAPTER["autoABC-prev-early.sh" if early else "autoABC-prev.sh"]
        leaf = OVERLAY if overlay_mode else adapter
        self.leaf = None
        if chain in ("mkv", "mkv_dac"):
            put(self.u/"bdpprog", mkv)
            put(self.mkv/"user.conf", b"foreign MKV", 0o644)
        if chain in ("dac", "mkv_dac"):
            put(self.dac/"bdpprog", DAC)
            put(self.dac/"dac71.sh", b"#!/bin/sh\n# never executed\n")
            put(self.dac/"server.conf", b"preserve server config", 0o644)
            slot = self.u/("bdpprog.prev" if chain=="mkv_dac" else "bdpprog")
            put(slot, DAC)
            self.leaf = self.dac/"bdpprog.next"
        elif chain=="mkv":
            self.leaf = self.u/"bdpprog.prev"
        elif chain=="promoted":
            self.leaf = self.u/"bdpprog"
        else:
            raise ValueError(chain)
        put(self.leaf, leaf)
        if overlay_mode:
            self.bm = self.u/"jb_overlay/bin/brick_monitor"
            self.real = self.u/"jb_overlay/bin/brick_monitor.autoABC_real_v110"
            self.auto = self.u/"jb_overlay/autostart.sh"
            put(self.d/"BRICK_MONITOR_SOURCE_SHA", (R.digest(BM)+"\n").encode(), 0o644)
            put(self.bm, ADAPTER["autoABC-brick-wrapper.sh"] if early else BM)
            if early:
                put(self.real, BM)
                put(self.auto, ORIG_AUTO)
            else:
                put(self.auto, ORIG_AUTO+SUFFIX)
                for n, data in {
                    "AUTOSTART_ORIG_MODE":b"644\n",
                    "AUTOSTART_ORIG_EOF":b"LF\n",
                    "AUTOSTART_ORIG_SIZE":(str(len(ORIG_AUTO))+"\n").encode(),
                    "AUTOSTART_ORIG_SHA":(R.digest(ORIG_AUTO)+"\n").encode(),
                }.items():
                    put(self.d/n, data, 0o644)
        # Repoint only filesystem paths and hardware fixture digests.
        s = SCRIPT.replace(R.BB_SHA, R.digest(BB)).replace(BM_STOCK_SHA, R.digest(BM)).replace(R.OVERLAY_SHA, R.digest(OVERLAY))
        # The autostart owned block includes absolute path text on real devices.
        # Substitute its expected text and the fixture block consistently.
        # Replace in one pass: a sandbox root under /tmp must not itself
        # be processed by the /tmp/ replacement.
        import re
        paths = {"/mnt/ubi_boot":str(self.u), "/mnt/sd*":str(path/"sd*"),
                 "/tmp/":str(self.tmp)+"/", "/proc/":str(self.proc)+"/"}
        s = re.sub("|".join(map(re.escape, paths)), lambda m: paths[m.group(0)], s)
        for cli in ("/usr/local/bin/cliprog", "/usr/bin/cliprog", "/bin/cliprog"):
            s = s.replace(cli, str(path/"no-cli"))
        if overlay_mode and not early:
            put(self.auto, ORIG_AUTO+SUFFIX.replace(b"/mnt/ubi_boot", str(self.u).encode()))
        put(self.script, s.encode())
        put(self.usb/"AutoScript/autoABC-uninstall.id", R.USB_ID, 0o644)
        put(self.usb/"AutoScript/autoABC-uninstall.sh", SCRIPT.encode())
        put(path/"bin/sync", b"#!/bin/sh\nexit 0\n")
        self.env = dict(os.environ, PATH=str(path/"bin")+":"+os.environ["PATH"])
    def run(self):
        p = subprocess.run(["sh", str(self.script)], env=self.env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=30)
        log = self.log.read_text() if self.log.exists() else ""
        result = self.result.read_text() if self.result.exists() else ""
        return p.returncode, result, log
    def expected_success(self):
        want = snapshot(self.u)
        want = {k:v for k,v in want.items() if k != "autoABC" and not k.startswith("autoABC/")}
        if not self.mode.startswith("OVERLAY"):
            del want[str(self.leaf.relative_to(self.u))]
        elif "EARLY" in self.mode:
            want[str(self.bm.relative_to(self.u))] = (BM, 0o755)
            del want[str(self.real.relative_to(self.u))]
        else:
            want[str(self.auto.relative_to(self.u))] = (ORIG_AUTO, 0o644)
        return want

class Recovery(unittest.TestCase):
    def one(self, version, mode, chain, mkv=MKV23, check=False):
        with tempfile.TemporaryDirectory(prefix="abc-recovery-") as p:
            f = Fixture(Path(p), version, mode, chain, mkv)
            before = snapshot(f.u)
            if check:
                (f.usb/"AutoScript/CHECKONLY").touch()
            want = before if check else f.expected_success()
            rc, result, log = f.run()
            self.assertEqual(rc, 0, log+result)
            self.assertIn("COMPATIBLE" if check else "UNINSTALLED", result)
            self.assertEqual(snapshot(f.u), want)
            self.assertEqual((f.tmp/"stopped").exists(), not check)
            if not check and chain in ("dac", "mkv_dac") and not mode.startswith("OVERLAY"):
                self.assertIn("AUTOABC_LEAF_REMOVED=", log)
                self.assertFalse((f.dac/"bdpprog.next").exists())

    def test_syntax(self):
        p = subprocess.run(["sh", "-n"], input=SCRIPT.encode(), capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_all_builds_mkv_modes_and_dac(self):
        for v in R.VERSIONS:
            for mode in ("OPPODV_PREV_110", "OPPODV_PREV_EARLY_110"):
                for chain in ("promoted", "mkv", "dac", "mkv_dac"):
                    for mkv in ((MKV23, MKV241) if chain.startswith("mkv") else (MKV23,)):
                        with self.subTest(v=v, mode=mode, chain=chain, mkv=R.digest(mkv)[:8]):
                            self.one(v, mode, chain, mkv)

    def test_all_builds_overlay_modes(self):
        for v in R.VERSIONS:
            for suffix in ("AUTOSTART_110", "EARLYBOOT_110"):
                for chain in ("promoted", "dac"):
                    with self.subTest(v=v, mode="OVERLAY_"+suffix, chain=chain):
                        self.one(v, "OVERLAY_"+suffix, chain)
                for chain in ("promoted", "mkv", "dac", "mkv_dac"):
                    with self.subTest(v=v, mode="OVERLAY_MKV_"+suffix, chain=chain):
                        self.one(v, "OVERLAY_MKV_"+suffix, chain, MKV241)

    def test_checkonly_preserves_all_files(self):
        for mode in ("OPPODV_PREV_EARLY_110", "OVERLAY_MKV_EARLYBOOT_110",
                     "OVERLAY_MKV_AUTOSTART_110"):
            for chain in ("promoted", "mkv", "dac", "mkv_dac"):
                with self.subTest(mode=mode, chain=chain):
                    self.one("1.1.3", mode, chain, MKV241, check=True)

    def test_unknown_or_ambiguous_chain_never_stops_or_deletes(self):
        for mutation in ("wrong-build", "wrong-leaf", "missing-leaf", "linked-leaf",
                         "unknown-wrapper", "wrong-canonical", "linked-dac-dir",
                         "unexpected-prev", "stale-mkv", "unexpected-overlay",
                         "duplicate-leaf", "bad-busybox", "wrong-mode"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory(prefix="abc-bad-") as p:
                f = Fixture(Path(p), "1.1.3", "OPPODV_PREV_EARLY_110", "dac")
                if mutation=="wrong-build": put(f.d/"BUILD_ID", b"1.1.0\n", 0o644)
                elif mutation=="wrong-leaf": put(f.leaf, b"foreign")
                elif mutation=="missing-leaf": f.leaf.unlink()
                elif mutation=="linked-leaf":
                    f.leaf.unlink(); f.leaf.symlink_to(f.dac/"bdpprog")
                elif mutation=="unknown-wrapper": put(f.u/"bdpprog", DAC+b"# changed\n")
                elif mutation=="wrong-canonical": put(f.dac/"bdpprog", b"changed")
                elif mutation=="linked-dac-dir":
                    other=f.root/"dac-external"; f.dac.rename(other); f.dac.symlink_to(other, target_is_directory=True)
                elif mutation=="unexpected-prev": put(f.u/"bdpprog.prev", b"another owner")
                elif mutation=="stale-mkv": f.mkv.mkdir()
                elif mutation=="unexpected-overlay": (f.u/"jb_overlay").mkdir()
                elif mutation=="duplicate-leaf": put(f.u/"bdpprog", ADAPTER["autoABC-prev-early.sh"])
                elif mutation=="bad-busybox": put(f.d/"bin/busybox", BB+b"# changed\n")
                elif mutation=="wrong-mode": put(f.d/"INSTALL_MODE", b"UNKNOWN\n")
                before = snapshot(f.u)
                rc, result, log = f.run()
                self.assertNotEqual(rc, 0, log)
                self.assertIn("FAILED", result)
                self.assertEqual(snapshot(f.u), before)
                self.assertFalse((f.tmp/"stopped").exists())

    def test_recheck_after_stop(self):
        with tempfile.TemporaryDirectory(prefix="abc-race-") as p:
            f = Fixture(Path(p), "1.1.3", "OPPODV_PREV_EARLY_110", "mkv_dac", MKV241)
            put(f.d/"stop.sh", ('#!/bin/sh\nprintf "# changed\\n" >> "'+str(f.u/"bdpprog")+'"\nexit 0\n').encode())
            rc, result, log = f.run()
            self.assertNotEqual(rc, 0, log)
            self.assertIn("boot chain changed during cleanup", result)
            self.assertTrue(f.d.exists())
            self.assertEqual(f.leaf.read_bytes(), ADAPTER["autoABC-prev-early.sh"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
