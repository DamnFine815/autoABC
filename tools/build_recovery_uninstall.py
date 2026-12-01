#!/usr/bin/env python3
"""Build a guarded multi-version recovery uninstaller from pinned releases."""
from pathlib import Path
import argparse
import re
from hashlib import sha256
from zipfile import ZipFile
from io import BytesIO
from build_release_1_1_3 import validate_zip, validate_manifest, repack, replace_once, demand

VERSIONS = {
    "1.1.1": ("66df415b7f65183ec0ed349548e9e1a8e2edf9a988f0ba242132b99a37d033f1",
              "e7f568ccd430b430b3395b0c517df8f92a1624907ecdb00e0e8e092de90e012d"),
    "1.1.2": ("ab1dc00dfd77cd68a8755385853a96032fe76a8d0256a01ae36368ac08d00831",
              "2913ab8a655c77a1a5b284dfd27409c02af6aa792269a520ed38012632200d9a"),
    "1.1.3": ("ab943075d901bb0f5d16cb24078a7528d6a01517d1512563d667ab9019284064",
              "fabd8ff82be72b8ac9815954264f13960112ac38d8759c82445b5545f9376ff2"),
}
SCRIPT = "AutoScript/autoABC-uninstall.sh"
IDENT = "AutoScript/autoABC-uninstall.id"
NAME = "autoABC-1.1.1-1.1.3-recovery-uninstall.zip"
USB_ID = b"recovery-1.1.1-1.1.3\n"
DAC_SHA = "2d138c755f59637d65e1ee7855c1239b04a0d37cd086e602677f082ab88e91c2"
MKV241_SHA = "8978c9a80f766b967631dc1ea6f9471ad48c932dac9638396d594fbb0099f9e4"
MKV23_SHA = "630bba8355379fe1731a28849881e5af5d39545794ea08e734d0fcbddd594321"
OVERLAY_SHA = "cfe0d2aab573f92c8a054018a7e9419590ae572adbcec689995b9638b3f26b24"
ADAPTERS = {
    "autoABC-prev-early.sh": "aabdc8c78c67449c1751909c47d0434569a31d021887caa39807b5aa52ae579e",
    "autoABC-prev.sh": "504833a82b01e0d87819b50f2e0736739646c67cccc1d89ccb3e080dd90c0bfa",
    "autoABC-brick-wrapper.sh": "d080667d48f2166ea633eee3dc539abe0865334828590c5d2b482cd41226cff8",
}
BB_SHA = "cd04052b8b6885f75f50b2a280bfcbf849d8710c8e61d369c533acf307eda064"

def digest(data):
    return sha256(data).hexdigest()

def normalize(script):
    # Compare removal logic, ignoring only headers, build IDs and allowlists.
    out = []
    for line in script.decode("utf-8").splitlines():
        if line.startswith("# autoABC 1.1."):
            continue
        if re.match(r'^MKV_WRAPPER_[A-Z0-9_]+_SHA=', line):
            continue
        if re.match(r'^\s*"\$MKV_WRAPPER_[A-Z0-9_]+_SHA"\)', line):
            continue
        out.append(re.sub(r'1\.1\.[123]', '1.1.x', line))
    return "\n".join(out)

HELPERS = r'''
# Exact reviewed DAC wrapper: run51/oppo-udp205-usb-dac-7.1,
# Git blob 8ab3c7f410200190aba6c005ec327dd38cb76160.
# Remove only the verified autoABC leaf, never the foreign boot wrapper.
DAC="$U/oppo-dac71"
NEXT="$DAC/bdpprog.next"
DAC_WRAPPER_SHA='@DAC_SHA@'
OVERLAY_LAUNCHER_SHA='@OVERLAY_SHA@'
absent(){ [ ! -e "$1" ] && [ ! -L "$1" ]; }
known_file(){ [ -f "$1" ] && [ ! -L "$1" ] && [ -x "$1" ] && [ "$(checksum "$1")" = "$2" ]; }
safe_dir(){ [ -d "$1" ] && [ ! -L "$1" ]; }
dac_chain_known(){
    safe_dir "$DAC" &&
    known_file "$1" "$DAC_WRAPPER_SHA" &&
    known_file "$DAC/bdpprog" "$DAC_WRAPPER_SHA" &&
    [ -f "$DAC/dac71.sh" ] && [ ! -L "$DAC/dac71.sh" ] && [ -x "$DAC/dac71.sh" ] &&
    known_file "$NEXT" "$2"
}
# The leaf is the exact autoABC adapter (MKV-only modes) or the
# unchanged overlay launcher (combined modes).
inspect_chain(){
    CHAIN_KIND=''; CHAIN_MKV_SHA=''; CHAIN_LEAF=''
    EXPECTED_LEAF_SHA="$1"
    if mkv_wrapper_known; then
        safe_dir "$MKVD" || return 1
        CHAIN_MKV_SHA="$MKV_CHECKED_SHA"
        if known_file "$PREV" "$EXPECTED_LEAF_SHA"; then
            CHAIN_KIND=MKV; CHAIN_LEAF="$PREV"
        elif dac_chain_known "$PREV" "$EXPECTED_LEAF_SHA"; then
            CHAIN_KIND=MKV_DAC; CHAIN_LEAF="$NEXT"
        else return 1; fi
    elif absent "$PREV" && absent "$MKVD"; then
        if known_file "$MKV" "$EXPECTED_LEAF_SHA"; then
            CHAIN_KIND=PROMOTED; CHAIN_LEAF="$MKV"
        elif dac_chain_known "$MKV" "$EXPECTED_LEAF_SHA"; then
            CHAIN_KIND=DAC; CHAIN_LEAF="$NEXT"
        else return 1; fi
    else return 1; fi
    # Do not leave a duplicate saved adapter for a later DAC uninstall.
    if [ "$CHAIN_LEAF" != "$NEXT" ] && safe_dir "$DAC" && [ -f "$NEXT" ] &&
        [ ! -L "$NEXT" ] && [ "$(checksum "$NEXT")" = "$EXPECTED_LEAF_SHA" ]; then
        return 1
    fi
    return 0
}
chain_diagnostic(){
    for CF in "$MKV" "$PREV" "$DAC/bdpprog" "$NEXT"; do
        if [ -f "$CF" ] && [ ! -L "$CF" ]; then
            echo "BOOT_FILE=$CF SHA256=$(checksum "$CF")"
        elif [ -L "$CF" ]; then echo "BOOT_FILE=$CF SYMLINK";
        else echo "BOOT_FILE=$CF MISSING_OR_NOT_REGULAR"; fi
    done
}
pin_chain(){
    inspect_chain "$1" || { chain_diagnostic; fail 'unrecognized or ambiguous boot chain; no boot files changed'; }
    PIN_KIND="$CHAIN_KIND"; PIN_MKV_SHA="$CHAIN_MKV_SHA"; PIN_LEAF="$CHAIN_LEAF"; PIN_SHA="$1"
    echo "BOOT_CHAIN=VERIFIED KIND=$PIN_KIND LEAF=$PIN_LEAF SHA256=$PIN_SHA MKV_SHA256=$PIN_MKV_SHA"
}
recheck_chain(){
    inspect_chain "$PIN_SHA" &&
    [ "$CHAIN_KIND" = "$PIN_KIND" ] && [ "$CHAIN_MKV_SHA" = "$PIN_MKV_SHA" ] &&
    [ "$CHAIN_LEAF" = "$PIN_LEAF" ]
}
'''

def transform(original):
    s = original.decode("utf-8")
    s = replace_once(s, "VERSION='1.1.3'", "VERSION='1.1.1-1.1.3 recovery'")
    s = replace_once(s, "ID='1.1.3'", "ID='recovery-1.1.1-1.1.3'")
    s = replace_once(s, "GUARD='/tmp/autoabc110-uninstaller.ran'", "GUARD='/tmp/autoabc-recovery-uninstaller.ran'")
    s = replace_once(s,
        "[ ! -L \"$D/BUILD_ID\" ] && [ \"$(cat \"$D/BUILD_ID\" 2>/dev/null)\" = \"$ID\" ] || fail 'uninstaller build mismatch; use matching autoABC uninstaller'",
        '''[ -f "$D/BUILD_ID" ] && [ ! -L "$D/BUILD_ID" ] || fail 'missing or unsafe installed build ID'
INSTALLED_ID="$(cat "$D/BUILD_ID" 2>/dev/null)"
case "$INSTALLED_ID" in 1.1.1|1.1.2|1.1.3) ;; *) fail 'unsupported installed build; only 1.1.1, 1.1.2, 1.1.3 are accepted';; esac
echo "INSTALLED_BUILD=$INSTALLED_ID"''')
    s = replace_once(s, "MKV_BOOT_SHA=''", "MKV_WRAPPER_241_SHA='" + MKV241_SHA + "'\nMKV_BOOT_SHA=''")
    s = replace_once(s, '''      "$MKV_WRAPPER_22_SHA") MKV_KNOWN_VERSION='2.2.0/2.3.0-beta'; return 0 ;;''',
        '''      "$MKV_WRAPPER_22_SHA") MKV_KNOWN_VERSION='2.2.0/2.3.0/2.4.0-beta'; return 0 ;;
      "$MKV_WRAPPER_241_SHA") MKV_KNOWN_VERSION='2.4.1-beta'; return 0 ;;''')
    s = replace_once(s, "cleanup(){", HELPERS.replace("@DAC_SHA@", DAC_SHA).replace("@OVERLAY_SHA@", OVERLAY_SHA) + "\ncleanup(){")
    a = s.index("# Dual install's boot chain")
    b = s.index("# PRE-VERIFY everything", a)
    s = s[:a] + '''# Combined installations must retain the exact overlay predecessor.
case "$MODE" in
  OVERLAY_MKV_AUTOSTART_110|OVERLAY_MKV_EARLYBOOT_110)
    pin_chain "$OVERLAY_LAUNCHER_SHA" ;;
esac
''' + s[b:]
    a = s.index('    [ ! -L "$MKV" ] && [ -f "$MKV" ]', s.index("# PRE-VERIFY everything"))
    b = s.index("  OVERLAY_AUTOSTART_110|OVERLAY_MKV_AUTOSTART_110)", a)
    s = s[:a] + '''    pin_chain "$ADAPTER_EXPECTED_SHA" ;;
''' + s[b:]
    a = s.index("# Re-verify foreign combined-mode ownership")
    b = s.index("# Confirm stop before unlinking anything.", a)
    s = s[:a] + '''case "$MODE" in
  OPPODV_PREV_110|OPPODV_PREV_EARLY_110|OVERLAY_MKV_AUTOSTART_110|OVERLAY_MKV_EARLYBOOT_110)
    recheck_chain || fail 'boot chain changed during preflight' ;;
esac
# Optional marker: static checks only, no stop or persistent changes.
if [ -e "$S/CHECKONLY" ] || [ -L "$S/CHECKONLY" ]; then
    [ -f "$S/CHECKONLY" ] && [ ! -L "$S/CHECKONLY" ] || fail 'invalid CHECKONLY marker'
    echo "CHECKONLY=PASS BUILD=$INSTALLED_ID MODE=$MODE STATIC_OWNERSHIP_ONLY=YES"
    write_result COMPATIBLE 'Static ownership checks passed. No runtime stopped or boot files changed. Remove CHECKONLY and fully power-cycle before uninstall.'
    exit 0
fi
''' + s[b:]
    a = s.index('    if [ "$SUBMODE" = CHAINED ]; then')
    b = s.index("  OVERLAY_AUTOSTART_110|OVERLAY_MKV_AUTOSTART_110)", a)
    s = s[:a] + '''    recheck_chain || fail 'boot chain changed during cleanup'
    case "$PIN_LEAF" in "$MKV"|"$PREV"|"$NEXT") ;; *) fail 'unsafe predecessor path';; esac
    rm -f "$PIN_LEAF" || fail 'cannot unlink autoABC predecessor'
    absent "$PIN_LEAF" || fail 'autoABC predecessor still present'
    echo "AUTOABC_LEAF_REMOVED=$PIN_LEAF" ;;
''' + s[b:]
    s = replace_once(s, '    BEFORE_SHA="$(checksum "$AUTO")"',
        '''    if [ "$MODE" = OVERLAY_MKV_AUTOSTART_110 ]; then recheck_chain || fail 'combined boot chain changed during cleanup'; fi
    BEFORE_SHA="$(checksum "$AUTO")"''')
    s = replace_once(s, '    cp -p "$REAL" "$TMP" || fail',
        '''    if [ "$MODE" = OVERLAY_MKV_EARLYBOOT_110 ]; then recheck_chain || fail 'combined boot chain changed during cleanup'; fi
    cp -p "$REAL" "$TMP" || fail''')
    s = replace_once(s, 'echo "UNINSTALL_VERSION=$VERSION MODE=$MODE"',
        'echo "UNINSTALL_VERSION=$VERSION MODE=$MODE BUILD=$INSTALLED_ID"')
    return s.encode("utf-8")

def build(inputs, output):
    originals = {}
    tss = []
    for version, (uninstall_sha, install_sha) in VERSIONS.items():
        with validate_zip(inputs / f"autoABC-{version}-uninstall.zip", uninstall_sha) as z:
            validate_manifest(z, "SHA256SUMS_RELEASE")
            demand(z.read(IDENT) == (version + "\n").encode(), "unexpected USB ID " + version)
            originals[version] = z.read(SCRIPT)
            tss.append(z.read("AutoScript/AutoScript.TSS"))
        with validate_zip(inputs / f"autoABC-{version}-install.zip", install_sha) as z:
            validate_manifest(z, "SHA256SUMS_RELEASE")
            for name, want in ADAPTERS.items():
                demand(digest(z.read("AutoScript/" + name)) == want, "adapter differs: " + version + " " + name)
            demand(digest(z.read("AutoScript/autoABC/bin/busybox")) == BB_SHA, "BusyBox differs: " + version)
    demand(len(set(tss)) == 1, "USB launch scripts differ")
    for v in ("1.1.1", "1.1.2"):
        if normalize(originals[v]) != normalize(originals["1.1.3"]):
            import difflib
            print("\n".join(difflib.unified_diff(normalize(originals[v]).splitlines(), normalize(originals["1.1.3"]).splitlines(), fromfile=v, tofile="1.1.3")))
            raise ValueError("published removal logic differs: " + v)
    print("SOURCE_COMPATIBILITY=PASS all three published installers/uninstallers")
    with ZipFile(inputs / "autoABC-1.1.3-uninstall.zip") as old:
        payload = repack(old, {SCRIPT: transform(originals["1.1.3"]), IDENT: USB_ID})
    with ZipFile(BytesIO(payload)) as z:
        validate_manifest(z, "SHA256SUMS_RELEASE")
        demand(z.testzip() is None, "ZIP CRC failed")
    output.mkdir(parents=True, exist_ok=True)
    (output / NAME).write_bytes(payload)
    print("RECOVERY_PACKAGE=PASS", NAME, len(payload), digest(payload))

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    build(a.inputs, a.output)
