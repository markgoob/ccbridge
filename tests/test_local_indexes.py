"""Offline tests for the locally generated indexes and the optional manuals.

api_index.json and the allegro_guide manuals are not shipped: indexer.py
--api-index builds the first from a running session, and the user (or
batchdoc.py) fills the second. These tests pin that behaviour without Allegro:
FakeAllegro answers the listFunctions request on a temporary IO directory.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _safety import ROOT, SafeTestCase  # noqa: E402

import allegro_eval  # noqa: E402
import batchdoc  # noqa: E402
import indexer  # noqa: E402
import mcp_server  # noqa: E402
from fake_allegro import FakeAllegro  # noqa: E402

NAMES = ["axlDBCreateLine", "axlGetDrawingName", "axlShapeDeleteVoids"]
RELEASE = "TEST-RELEASE"


class ListFunctionsFake(FakeAllegro):
    """FakeAllegro that also answers indexer.API_CODE the way the SKILL would.

    %L prints a symbol bare; a stray console line in the capture must be
    ignored. `report` overrides the count the session claims.
    """

    names = NAMES
    report = None

    def _interpret(self, body, out):
        if 'listFunctions("^axl")' in body:
            out.append("*WARNING* unrelated console line")
            out.extend(reversed(self.names))
            n = len(self.names) if self.report is None else self.report
            return f'({n} "{RELEASE}")'
        return super()._interpret(body, out)


def no_sendcmd(_explicit=None):
    # The poller is the real transport; without sendcmd the request still lands.
    raise allegro_eval.BridgeError("allegro_sendcmd.exe not found (offline test)")


class ApiIndexBuild(SafeTestCase):

    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(allegro_eval, "find_sendcmd", no_sendcmd),
                  mock.patch.object(allegro_eval, "WITHDRAW_LINGER", 0.3)):
            p.start()
            self.addCleanup(p.stop)
        # Stand-in for the default IO directory: it must stay untouched.
        self.default_io = self.make_iodir()
        p = mock.patch.object(allegro_eval, "IO_DIR", self.default_io)
        p.start()
        self.addCleanup(p.stop)

    def start_fake(self, iodir, **attrs):
        fake = ListFunctionsFake(iodir, "v2")
        for k, v in attrs.items():
            setattr(fake, k, v)
        fake.start()
        self.addCleanup(fake.stop)
        return fake

    def run_main(self, argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = indexer.main(argv)
        return rc, err.getvalue()

    def test_api_index_uses_the_given_iodir_and_writes_the_index(self):
        io_dir = self.make_iodir()
        fake = self.start_fake(io_dir)
        out = os.path.join(self.make_iodir(), "api_index.json")
        with mock.patch.object(indexer, "API_OUTPUT", out):
            rc, err = self.run_main(["--api-index", "--iodir", io_dir, "--timeout", "10"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(fake.executed), 1)
        self.assertIn('listFunctions("^axl")', fake.executed[0][1])
        self.assertEqual(os.listdir(self.default_io), [],
                         "the default IO directory must not be touched")
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["symbols"], sorted(NAMES))
        self.assertEqual(data["release"], RELEASE)
        self.assertEqual(data["count"], len(NAMES))
        self.assertRegex(data["extracted"], r"^\d{4}-\d\d-\d\d$")
        with mock.patch.object(mcp_server, "API_INDEX", out):
            self.assertEqual(mcp_server.load_symbols(), (sorted(NAMES), RELEASE))

    def test_api_index_default_iodir_is_resolved_at_run_time(self):
        fake = self.start_fake(self.default_io)
        out = os.path.join(self.make_iodir(), "api.json")
        rc, err = self.run_main(["--api-index", "--out", out, "--timeout", "10"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(fake.executed), 1)
        self.assertTrue(os.path.isfile(out))

    def test_incomplete_capture_writes_nothing(self):
        io_dir = self.make_iodir()
        self.start_fake(io_dir, report=len(NAMES) + 1)
        out = os.path.join(self.make_iodir(), "api_index.json")
        rc, err = self.run_main(["--api-index", "--iodir", io_dir, "--out", out,
                                 "--timeout", "10"])
        self.assertEqual(rc, 1)
        self.assertIn("nothing was written", err)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(os.listdir(self.default_io), [])

    def test_iodir_without_api_index_is_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            indexer.main(["--iodir", self.make_iodir()])


class ApiTool(SafeTestCase):

    def test_missing_index_explains_and_makes_no_live_call(self):
        missing = os.path.join(self.make_iodir(), "api_index.json")

        def no_eval(*a, **k):
            raise AssertionError("allegro_api must not call Allegro without an index")

        with mock.patch.object(mcp_server, "API_INDEX", missing), \
                mock.patch.object(mcp_server, "evaluate", no_eval):
            text = mcp_server.tool_api({"pattern": "axlDBCreateLine"})
        self.assertIn("python indexer.py --api-index", text)
        self.assertIn("Allegro open", text)

    def test_index_present_probes_matches(self):
        path = os.path.join(self.make_iodir(), "api_index.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"release": RELEASE, "symbols": NAMES}, fh)
        calls = []

        def fake_eval(code, **k):
            calls.append(code)
            return {"output": "axlDBCreateLine  (points)\n", "result": "ok"}

        with mock.patch.object(mcp_server, "API_INDEX", path), \
                mock.patch.object(mcp_server, "evaluate", fake_eval), \
                mock.patch.object(mcp_server, "USAGE_INDEX", path + ".absent"):
            text = mcp_server.tool_api({"pattern": "axlDBCreateLine"})
        self.assertEqual(len(calls), 1)
        self.assertIn(f"1 match(es) in {RELEASE} index", text)


class GuideTool(SafeTestCase):

    def guide(self, directory, name):
        with mock.patch.dict(os.environ, {mcp_server.GUIDE_ENV: directory}):
            return mcp_server.tool_guide({"name": name})

    def test_default_folder_is_docs_local(self):
        env = {k: v for k, v in os.environ.items() if k != mcp_server.GUIDE_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(mcp_server.guide_dir(), os.path.join(ROOT, "docs", "local"))

    def test_missing_folder_explains_how_to_supply_manuals(self):
        text = self.guide(os.path.join(self.make_iodir(), "absent"), "extracta")
        self.assertIn("no manuals found", text)
        self.assertIn("batchdoc.py", text)
        self.assertIn("Markdown", text)
        self.assertNotIn("re-clone", text)

    def test_sections_from_a_supplied_book(self):
        d = self.make_iodir()
        with open(os.path.join(d, "my_reference.md"), "w", encoding="utf-8") as fh:
            fh.write("# Title\n\n## Shapes\nchapter text\n\n### axlShapeDeleteVoids\n"
                     "deletes voids\n\n### axlDBCreateLine\ncreates a line\n\n## Other\nx\n")
        with open(os.path.join(d, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("## ignored\n")
        text = self.guide(d, "axlShapeDeleteVoids")
        self.assertIn("=== my_reference — axlShapeDeleteVoids ===", text)
        self.assertIn("deletes voids", text)
        self.assertNotIn("creates a line", text)
        chapter = self.guide(d, "Shapes")
        self.assertIn("creates a line", chapter)
        self.assertNotIn("## Other", chapter)
        self.assertIn("no guide section matching 'ignored'", self.guide(d, "ignored"))

    def test_batchdoc_writes_into_the_guide_folder(self):
        src = os.path.join(self.make_iodir(), "SPB_X", "share", "pcb", "batchhelp")
        os.makedirs(src)
        with open(os.path.join(src, "extracta.txt"), "w", encoding="utf-8") as fh:
            fh.write("extracta [options] <design> <cmd> <out>\n## not a heading\n")
        guide = self.make_iodir()
        with mock.patch.dict(os.environ, {batchdoc.GUIDE_ENV: guide}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(batchdoc.main(["--src", src]), 0)
        self.assertEqual(os.listdir(guide), [batchdoc.BOOK_NAME])
        text = self.guide(guide, "extracta")
        self.assertIn("extracta [options]", text)
        self.assertIn("source: SPB_X/extracta.txt", text)
        self.assertNotIn("=== batch_programs — not a heading", self.guide(guide, "not a heading"))


class ToolTable(SafeTestCase):

    def test_tool_names_and_schemas_are_unchanged(self):
        tools = {t["name"]: t["inputSchema"] for t in mcp_server.TOOLS}
        self.assertEqual(list(tools), ["allegro_eval", "allegro_command", "allegro_cookbook",
                                       "allegro_api", "allegro_doc", "allegro_guide",
                                       "allegro_lib", "allegro_status"])
        self.assertEqual(tools["allegro_guide"]["required"], ["name"])
        self.assertEqual(set(tools["allegro_guide"]["properties"]), {"name"})
        self.assertEqual(tools["allegro_api"]["required"], ["pattern"])
        self.assertEqual(tools["allegro_lib"]["required"], ["pattern"])
        self.assertEqual(set(tools["allegro_eval"]["properties"]), {"code", "timeout", "design"})
        self.assertEqual(set(mcp_server.HANDLERS), set(tools))

    def test_descriptions_name_no_bundled_manual(self):
        text = " ".join(t["description"] for t in mcp_server.TOOLS)
        desc = {t["name"]: t["description"] for t in mcp_server.TOOLS}
        self.assertIn("CCBRIDGE_GUIDE_DIR", desc["allegro_guide"])
        self.assertIn("batchdoc.py", desc["allegro_guide"])
        self.assertIn("indexer.py --api-index", desc["allegro_api"])
        self.assertNotRegex(text, r"docs[/\\]Allegro_")

    def test_lib_hint_is_generic(self):
        with mock.patch.object(mcp_server, "USAGE_INDEX",
                               os.path.join(self.make_iodir(), "absent.json")):
            text = mcp_server.tool_lib({"pattern": "via"})
        self.assertIn("python indexer.py --stats", text)
        self.assertNotIn(":\\", text)


def must_not_run(*_args, **_kwargs):
    raise AssertionError("the output guard should have stopped the run first")


class IndexerOutputGuard(SafeTestCase):
    """indexer.main refuses an output path inside a library root, in both modes.

    Every path is built from a temporary directory at run time; the drive
    letters, extended-length prefix and junction are assembled here too.
    """

    def make_lib(self):
        base = self.make_iodir()
        lib = os.path.join(base, "lib")
        os.mkdir(lib)
        return base, lib

    def run_guarded(self, lib, argv, **patches):
        targets = {"ROOTS": {"APD": (lib, False)},
                   "build_api_index": mock.Mock(side_effect=must_not_run),
                   "build": mock.Mock(side_effect=must_not_run)}
        targets.update(patches)
        err = io.StringIO()
        with contextlib.ExitStack() as stack:
            for name, value in targets.items():
                stack.enter_context(mock.patch.object(indexer, name, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(err))
            with self.assertRaises(SystemExit):
                indexer.main(argv)
        targets["build_api_index"].assert_not_called()
        targets["build"].assert_not_called()
        self.assertEqual(os.listdir(lib), [], "nothing may be written into the library")
        self.assertIn("refusing to write inside library root APD", err.getvalue())
        return err.getvalue()

    def test_a_api_index_out_inside_library_is_refused(self):
        _base, lib = self.make_lib()
        err = self.run_guarded(lib, ["--api-index", "--out",
                                     os.path.join(lib, "api_index.json")])
        self.assertNotIn("pass --out", err)
        # Default output (no --out) landing in the library adds the hint.
        err = self.run_guarded(lib, ["--api-index"],
                               API_OUTPUT=os.path.join(lib, "api_index.json"))
        self.assertIn("the default output sits next to indexer.py", err)

    def test_b_usage_out_inside_library_is_refused(self):
        _base, lib = self.make_lib()
        self.run_guarded(lib, ["--out", os.path.join(lib, "usage.json")])

    def test_c_sibling_with_shared_prefix_is_outside(self):
        base, lib = self.make_lib()
        os.mkdir(os.path.join(base, "lib2"))
        self.assertFalse(indexer._inside(os.path.join(base, "lib2", "x.json"), lib))
        self.assertTrue(indexer._inside(os.path.join(lib, "x.json"), lib))
        self.assertTrue(indexer._inside(lib, lib))

    @unittest.skipUnless(os.name == "nt", "case-insensitive paths are a Windows rule")
    def test_d_case_difference_is_inside(self):
        _base, lib = self.make_lib()
        self.assertTrue(indexer._inside(os.path.join(lib.upper(), "x.json"), lib))

    @unittest.skipUnless(os.name == "nt", "extended-length prefixes are Windows-only")
    def test_e_extended_length_prefix_is_inside(self):
        _base, lib = self.make_lib()
        prefix = os.sep * 2 + "?" + os.sep
        self.assertTrue(indexer._inside(prefix + os.path.join(lib, "x.json"), lib))

    def test_f_junction_into_library_is_inside(self):
        try:
            import _winapi
            create = _winapi.CreateJunction
        except (ImportError, AttributeError):
            self.skipTest("_winapi.CreateJunction is not available")
        base, lib = self.make_lib()
        junction = os.path.join(base, "j")
        try:
            create(lib, junction)
        except OSError as exc:
            self.skipTest(f"cannot create a junction here: {exc}")
        # Registered after make_iodir's cleanup, so it runs first (LIFO).
        self.addCleanup(os.rmdir, junction)
        self.assertTrue(indexer._inside(os.path.join(junction, "x.json"), lib))

    def test_g_other_drive_is_outside(self):
        _base, lib = self.make_lib()
        drive = os.path.splitdrive(lib)[0]
        other = ("Q:" if drive.upper() != "Q:" else "R:") + os.sep + "x.json"
        self.assertFalse(indexer._inside(other, lib))


if __name__ == "__main__":
    unittest.main()
