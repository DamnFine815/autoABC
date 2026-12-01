# Recovery uninstaller (autoABC 1.1.1–1.1.3)

Use the [additional recovery ZIP](https://github.com/DamnFine815/autoABC/releases/download/v1.1.3/autoABC-1.1.1-1.1.3-recovery-uninstall.zip) if the normal matching uninstaller refuses a changed boot owner. It accepts installed BUILD_ID 1.1.1, 1.1.2 or 1.1.3, retains the original safety checks and recognizes the exact reviewed oppo-dv-mkv v2.4.1-beta and UDP-205 DAC 7.1 wrapper. It removes only autoABC and its verified boot integration; it does not uninstall the DAC, jb_overlay or oppo-dv-mkv.

Extract only this ZIP onto a clean USB stick, stop playback, insert the stick and fully power-cycle. Check autoABC-uninstall-result.txt for UNINSTALLED, then remove the stick and unplug the player for ten seconds. An optional empty AutoScript/CHECKONLY file runs static ownership checks without stopping or deleting anything. Remove the marker and power-cycle before uninstalling. COMPATIBLE is only a static check, not a completed uninstall.

Unknown, missing, modified, duplicated or symlinked predecessors are deliberately refused. Send autoABC-uninstall.log if it fails. Never delete boot wrappers or backups by hand. Not for 1.1.0 or any other build. Host fixture validation is not a real-device test.

SHA-256: `de0c2a314039e3bb8faf77e6877497324c51d51f937b98e0d7f2856810682575`.
