from pathlib import Path
import tempfile
import unittest

from verify_desktop_only_nsis import verify_desktop_only_nsis


VALID_HOOK = '''!macro NSIS_HOOK_POSTINSTALL
  ; Remove only the obsolete Desktop copy; Chrome owns the independent extension.
  RMDir /r "$INSTDIR\\resources\\mode-engine\\extension"
!macroend
'''
VALID_NSIS = '''!include "installer-hooks.nsh"
Section "Install"
  !insertmacro NSIS_HOOK_POSTINSTALL
SectionEnd
'''


class VerifyDesktopOnlyNsisTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pla-nsis-verify-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.nsis = self.root / "installer.nsi"
        self.hook = self.root / "installer-hooks.nsh"
        self.nsis.write_text(VALID_NSIS, encoding="utf-8")
        self.hook.write_text(VALID_HOOK, encoding="utf-8")

    def verify(self):
        verify_desktop_only_nsis(self.nsis.read_text(encoding="utf-8"), self.nsis)

    def test_valid_generated_include_and_cleanup(self):
        self.verify()

    def test_missing_cleanup_rejected(self):
        self.hook.write_text("!macro NSIS_HOOK_POSTINSTALL\n!macroend\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exactly one cleanup"):
            self.verify()

    def test_duplicate_cleanup_rejected(self):
        self.hook.write_text(VALID_HOOK.replace("!macroend", VALID_HOOK.splitlines()[2] + "\n!macroend"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exactly one cleanup"):
            self.verify()

    def test_missing_postinstall_call_rejected(self):
        self.nsis.write_text('!include "installer-hooks.nsh"\nSectionEnd\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invoke NSIS_HOOK_POSTINSTALL"):
            self.verify()

    def test_browser_payload_in_hook_rejected(self):
        self.hook.write_text(VALID_HOOK + 'File "browser_extension\\background.js"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "forbidden browser payload"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
