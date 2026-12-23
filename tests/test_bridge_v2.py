"""Offline tests for ccbridge protocol v2 (read-write channel).

Run from the repository root:

    python -m unittest discover -s tests -v

No Allegro, no sendcmd, no live IO directory: every class inherits SafeTestCase
(tests/_safety.py). The SKILL side is modelled by tests/fake_allegro.py; the
real ccbridge.il is checked statically at the end of this file.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import multiprocessing
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _safety import ROOT, SafeTestCase  # noqa: E402

import allegro_eval  # noqa: E402
import bridge_io  # noqa: E402
import mcp_server  # noqa: E402
import req_check  # noqa: E402
from fake_allegro import FakeAllegro, Ownership, write_state_file  # noqa: E402

SKILL = os.path.join(ROOT, "skill", "ccbridge.il")
SEQ_SHAPE = re.compile(r"\b(\d+-[0-9a-f]{8})\b")


def slurp(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def seq_in(text: str) -> str:
    m = SEQ_SHAPE.search(text)
    return m.group(1) if m else ""


class FakeCase(SafeTestCase):
    """SafeTestCase plus a FakeAllegro on a temp IO directory."""

    def start_fake(self, iodir: str, mode: str = "v2", **kw) -> FakeAllegro:
        fake = FakeAllegro(iodir, mode, **kw)
        fake.start()
        self.addCleanup(fake.stop)
        return fake

    def short_linger(self, seconds: float = 0.3) -> None:
        p = mock.patch.object(allegro_eval, "WITHDRAW_LINGER", seconds)
        p.start()
        self.addCleanup(p.stop)


# ============================================================ wrapper / parser

class WrapperAndParser(SafeTestCase):

    def test_wrap_v2(self):
        text = allegro_eval.wrap('list("a")\n\n', "7")
        lines = text.split("\n")
        self.assertEqual(lines[0], 'ccBridgeSeq = "7"')
        self.assertEqual(lines[1], "or( errset( setq( ccBridgeRaw progn(")
        self.assertEqual(lines[2], 'list("a")', "user code starts on line 3")
        self.assertEqual(lines[3], ")) t) setq( ccBridgeRaw 'ccBridgeReqError))")
        self.assertEqual(req_check.check_text(text, protocol=True), [])

    def test_legacy_wrap_is_byte_identical_to_main(self):
        code = 'printf("x")\nlist(1 2)\n'
        old = f'ccBridgeSeq = "9"\nccBridgeRaw = progn(\n{code.rstrip()}\n)\n'
        self.assertEqual(allegro_eval.wrap(code, "9", legacy=True), old)

    def test_t8_wrap_line_one_carries_the_full_seq(self):
        self.assertEqual(allegro_eval.wrap("t", "1-deadbeef").split("\n")[0],
                         'ccBridgeSeq = "1-deadbeef"')

    def test_rw_gate_still_passes_payloads_it_cannot_judge(self):
        # Baseline: the rw gate is syntactic only.
        for payload in ('nil)\naxlSaveDesign()\nprogn(nil', "ccBridgeBusy = nil"):
            with self.subTest(payload[:20]):
                self.assertEqual(req_check.check_text(allegro_eval.wrap(payload, "1")), [])

    def test_sentinel_mapping(self):
        mapped = allegro_eval.map_sentinel({"status": "ok", "result": "ccBridgeReqError"})
        self.assertEqual((mapped["status"], mapped["result"]), ("error", "see OUTPUT section"))
        for other in ("t", "(1 2)", "ccBridgeNoResult"):
            with self.subTest(other):
                self.assertEqual(allegro_eval.map_sentinel({"status": "ok", "result": other}),
                                 {"status": "ok", "result": other})
        self.assertEqual(allegro_eval.map_sentinel({"status": "error", "result": "x"})["status"],
                         "error")

    V2_RESPONSE = ("CCBRIDGE/1\nseq: 12-0badcafe\nstatus: ok\nbridge: 2\n"
                   "claim: 1789000000-4\ncapture: yes\n---OUTPUT---\nline one\nline two\n"
                   "---RESULT---\n(1 2)\n---END---\n")

    def test_old_parser_reads_v2_response(self):
        # Verbatim copy of the pre-v2 parse_response (v1 allegro_eval.py).
        def old_parse_response(text: str) -> dict:
            header, _, body = text.partition("---OUTPUT---\n")
            output, _, tail = body.partition("\n---RESULT---\n")
            result, _, _ = tail.partition("---END---")
            meta = {}
            for line in header.splitlines():
                key, sep, value = line.partition(":")
                if sep:
                    meta[key.strip()] = value.strip()
            return {
                "seq": meta.get("seq", ""),
                "status": meta.get("status", ""),
                "output": output,
                "result": result.strip(),
            }
        old = old_parse_response(self.V2_RESPONSE)
        self.assertEqual(old, {"seq": "12-0badcafe", "status": "ok",
                               "output": "line one\nline two", "result": "(1 2)"})
        new = allegro_eval.parse_response(self.V2_RESPONSE)
        self.assertEqual((new["bridge"], new["claim"], new["capture"], new["complete"]),
                         ("2", "1789000000-4", "yes", True))

    def test_status_probe(self):
        self.assertEqual(req_check.check_text(allegro_eval.STATUS_PROBE, protocol=False), [])
        self.assertIn("ccBridgeVersion", allegro_eval.STATUS_PROBE)
        self.assertIn("length(ccBridgeGraves)", allegro_eval.STATUS_PROBE)


# ============================================================ req_check: '-' and '+'

class HyphenReading(SafeTestCase):
    """How the SKILL reader treats '-' and '+' between names.

    Measured headless on 17.4 S024 and 25.1 S050 (2026-12-01), identical on both:

        linereadstring("_la-_lb")         => ((_la - _lb))      _la=5 _lb=2 gives 3
        linereadstring("'no-form")        => (('no - form))     unbound variable - form
        linereadstring("'(no-form yes)")  => ('((no - form) yes))   no error, length 2
        linereadstring("'no\\\\-form")      => ('no\\-form)          one symbol

    Measured the same way on 2026-12-02 (lineread of one-line files, then load),
    again identical on both releases; the tests below quote the cases they rely on:

        `(x ',(n-1))         => (x '4)       a comma reaches the backquote around the quote
        ',(n-1)              => (n - 1)      a comma with no backquote is dropped
        '`,(n-1)             => `,(n - 1)    quoted backquote: all data
        'f/**/(a-b)          => 'f then (a - b)    a comment splits the call
        '1(a-b)              => read error
        q\\uote(a-b)          => (a - b)      \\u is u, so q\\uote is quote
        '(a \\( b)            => length 3     \\( \\) \\; \\" are symbol characters
        '-f(a-b) '!f(a-b) '~f(a-b)     => prefix operator around (f (a - b))
        '#f(a-b) '$f(a-b) ']f(a-b)     => (f (a - b)), the character is dropped
        'f\\<newline>(a-b)    => (f (a - b))  line continuation

    A later batch, same method and again identical on both releases, settled
    the readings the reader in req_check relies on beyond the ones above:

        '(1-a)  '(x 1.5-a)  '(x 0x1F-a)  '(x 10k-a)   => (1 - a) ...  a number on the left is data too
        '(x 1e-3)  '(x 1.5e+3)  '(x 2E-6)              => one float each
        '(x @a-b)  '(a-@b)   => (\\@a - b), (a - \\@b);   '(a@b c)  '(p@-q)  => read error
        list('f(x)(a-b))     => list('(f x) (a - b))     a glued ( after a call, list
        list('(x)(a-b))      => list('(x) (a - b))       or { } starts a new element
        list('{x}(a-b))      => list('progn(x) (a - b))
        list('"s"(a-b))      => read error
        list('v[n-1])        => list('v[(n - 1)])        an index stays inside the quote
        list('f,(a-b))       => list('f (a - b))         a dropped comma splits the call
        list(# (a-b))        => list((a - b))            # (  is not an array
        (#quote a-b)  (quote,(a-b))   => '(a - b)        still quote forms
        list(',@f(a-b))      => list('(\\@f (a - b)))      no backquote: , dropped, @ joins the name
        list('(x) .b(c-d))   => read error;  list('a. b(c-d))  => list('(a.(b (c - d))))
        `'(,'()->b(n-1))     => `'(,'funcall((nil->b) (n - 1)))   a quote takes any chain
        (quote -a-b)         => '((- a) - b);   (quote +a-b)  => ((quote + a) - b)
        list(v['](a-b)])  list('(x ']a-b))  list('a->b(c-d)'x)   => read error
        '(a$-b)  '(a#-b)  '(a}-b)  '(a-%b)   => (a - b), the character is ignored
        '(a $-b)             => (a (- b));     list('f$(c-d))  => list('(f (c - d)))

    An earlier rule flagged `_la-_lb` as "one symbol name". It was the wrong
    way round: on the SKILL code shipped with 17.4 and 25.1 (335 text .il
    files, all working) it fired 2226 times. The two rules below fire 0 times
    on the same files.
    """

    ARITHMETIC = [
        "_la-_lb",
        "if( n > 0 then n*f(n-1) else 1)",
        "define( ( addTwoNumbers x y ) x+y )",
        "for( i 1 8 y=y-100 )",
        "idx = idx+1",
        "list(_la -_lb)",
        "x = y-'a",
    ]

    NOT_FLAGGED = [
        "x = 'no\\-form",
        "x = '(no\\-form yes)",
        "x = stringToSymbol(\"no-form\")",
        "x = \"'no-form\"",
        "x = 1 ; 'no-form",
        "x = 1 /* '(no-form) */",
        "x = '(a -b)",
        # Not blocked on purpose: `(a ,n-1) gives (a (5 - 1)) for n = 5, but a
        # macro template legitimately carries infix code for later evaluation.
        "x = `(a ,n-1)",
    ]

    @staticmethod
    def hyphen_hits(src: str) -> list[str]:
        return [p for p in req_check.check_text(src, protocol=False)
                if "not one symbol" in p]

    def test_space_free_arithmetic_is_not_flagged(self):
        # The whole check_text() result, not just this rule's messages: a rule
        # that comes back under another wording must fail here too.
        for src in self.ARITHMETIC + ["_la-_lb"]:
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_quoted_name_with_operator_is_flagged(self):
        for src, token in (("x = 'no-form", "'no-form"),
                           ("f(?k 'a-b)", "'a-b"),
                           ("x = 'a+b", "'a+b"),
                           ("x = 'a-1", "'a-1")):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(repr(token), hits[0])
                self.assertIn("arithmetic form", hits[0])

    def test_operator_inside_quoted_list_is_flagged(self):
        for src, token in (("x = '(no-form yes)", "no-form"),
                           ("x = '(a (b c-1))", "c-1"),
                           ("memq(y '(no-form yes-form))", "yes-form")):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertTrue(any(repr(token) in h and "silently" in h for h in hits),
                                hits)

    def test_whitespace_after_the_quote_still_quotes_the_name(self):
        # Measured on both releases: linereadstring("' no-form") and "'\tno-form"
        # => (('no - form)); a newline after ' inside a loaded file errors the same
        # way; "' (no-form yes)" => ('((no - form) yes)).
        for src, line in (("x = ' no-form", 1), ("x = '\tno-form", 1),
                          ("x = '\n  no-form", 2), ("x = ' (no-form yes)", 1)):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertTrue(hits[0].startswith("line %d:" % line), hits)

    def test_quoted_string_then_subtraction_is_not_flagged(self):
        # linereadstring("'\"s\" a-b") => ('"s" (a - b)): the quote takes the
        # string; a-b is ordinary arithmetic. The blanked code shows only spaces
        # between ' and a-b, so the gap has to be read from the original text.
        for src in ("x = list('\"s\" a-b)", "x = list('\"s\"\n  a-b)",
                    "x = list(' \"s\" a-b)", "x = list('\"s\" (a-b))"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_double_quote_inside_a_comment_does_not_stop_the_quote(self):
        # A " inside a comment between ' and the name is not a string, so the
        # quote still reaches the name. Only a real string after ' stops it.
        for src, line in (("x = ' /* \" */ no-form", 1),
                          ("x = ' ; say \"hi\"\n  no-form", 2),
                          ("x = ' /* \" */ (no-form yes)", 1)):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertTrue(hits[0].startswith("line %d:" % line), hits)
        for src in ("x = list(' /* c */ \"s\" a-b)", "x = list(' ; c\n \"s\" a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_quote_function_forms_are_quoted_data(self):
        # Measured on both releases: quote(no-form) and (quote no-form) => (no - form)
        # with no error; length(quote((no-form yes))) => 2.
        for src in ("x = quote(no-form)", "x = (quote no-form)",
                    "x = quote((no-form yes))", "x = ( quote no-form)"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn("'no-form'", hits[0])
                self.assertIn("silently", hits[0])
        # Not quote forms: part of a longer name (? is a symbol character, and so
        # is any character after a backslash), quote as a plain argument inside a
        # call paren, or quote with whitespace before the paren. A function call
        # needs the paren right after the name: 25.1 reads quote (a-b) as the
        # variable quote, so (a-b) there is just another expression.
        for src in ("x = my_quote(a-b)", "x = quoted(a-b)", "x = (quotex a-b)",
                    "x = my?quote(a-b)", "x = (quote? a-b)",
                    "x = my\\quote(a-b)", "x = a\\\\quote(b-c)", "x = (quote\\-x a-b)",
                    "x = list(quote a-b)",
                    "x = quote (no-form)", "x = quote\r\n(no-form)",
                    "x = list('quote (a-b))", "x = list('quote \"s\" (a-b))",
                    "x = quote \"s\" (a-b)", "x = quote /* c */ (a-b)",
                    "x = quote /**/(a-b)", "x = quote/**/ (a-b)", "x = (\\\\quote a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_quote_after_quote_or_backslash_is_still_a_quote_form(self):
        # Measured on 25.1 S050: 'quote(a-b) => '(a - b) and \quote(a-b) => (a - b).
        # \q only escapes a character that is already a symbol character, so
        # \quote is the symbol quote; '\quote(a-b) is 'quote(a-b) again.
        # (\quote a-b) is (quote a-b) for the same reason.
        for src in ("x = 'quote(a-b)", "x = \\quote(a-b)", "x = '\\quote(a-b)",
                    "x = list(\\quote(a-b))", "x = (\\quote a-b)"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn("'a-b'", hits[0])
                self.assertIn("silently", hits[0])

    def test_quote_form_right_after_a_skipped_opener_is_still_reported(self):
        # 'quote (...) and '"s" (...) are not quote forms themselves, but the
        # (quote a-b) that follows is one: a-b is silent data and must be reported.
        for src in ("x = list('quote (quote a-b))", "x = quote (quote a-b)",
                    "x = quote /* c */ (quote a-b)", "x = 'quote\n(quote a-b)",
                    "x = list('\"s\" (quote a-b))", "x = '\"s\"'(a-b)", "x = '\"s\" ;c\n'(a-b)",
                    "x = '\"s\"'f(a-b)"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn("'a-b'", hits[0])
        hits = self.hyphen_hits("x = list('quote (quote a-b) 'quote (quote c-d))")
        self.assertEqual(len(hits), 2, hits)

    def test_comment_between_name_and_paren_breaks_the_call(self):
        # Measured on both releases: 'f/**/(a-b) reads as 'f followed by (a - b),
        # and quote/**/(a-b) as the variable quote followed by (a - b). A comment
        # splits the call like whitespace does, so (a-b) is evaluated, not data.
        for src in ("x = quote/**/(a-b)", "x = quote/* \" */(a-b)",
                    "x = quote/*a*//*b*/(a-b)", "x = 'f/**/(a-b)", "x = 'my?quote/**/(a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])
        # The (quote a-b) after such a split is still a quote form.
        hits = self.hyphen_hits("x = quote/**/(quote a-b)")
        self.assertEqual(len(hits), 1, hits)

    def test_quote_before_call_syntax_quotes_the_whole_call(self):
        # Measured: 'x(quote a-b) reads as (x quote (a - b)); a quote in front of
        # call syntax quotes the call, so everything inside the parens is data.
        # The name can be any symbol: one that merely ends in quote (my?quote,
        # x\quote, ?quote) is no exception; an earlier, looser quote( match
        # reported only those. A backquote between ' and the form changes
        # nothing: '`(...) is the quoted backquote list, all of it data.
        # A backslash at the end of a line continues it: 'f\<newline>(a-b) is
        # still the call (f (a - b)).
        for src, token in (("x = 'my?quote(a-b)", "a-b"), ("x = 'x\\quote(a-b)", "a-b"),
                           ("x = 'x\\\\quote(a-b)", "a-b"), ("x = '?quote(a-b)", "a-b"),
                           ("x = ' my?quote(a-b)", "a-b"), ("x = list('?quote(no-form))", "no-form"),
                           ("x = '/**/x\\quote(no-form)", "no-form"), ("x = `'my?quote(a-b)", "a-b"),
                           ("x = 'x(quote a-b)", "a-b"), ("x = 'f(quote (a-b))", "a-b"),
                           ("x = 'f(my?quote(a-b))", "a-b"), ("x = '?(quote a-b)", "a-b"),
                           ("x = 'f(a-b)", "a-b"), ("x = 'q\\uote(a-b)", "a-b"),
                           ("x = '`(my?quote(a-b))", "a-b"), ("x = '`(a-b c)", "a-b"),
                           ("x = '`f(a-b)", "a-b"), ("x = 'f\\ (a-b)", "a-b"),
                           ("x = 'f\\\n(a-b)", "a-b"), ("x = 'f\\\r\n(a-b)", "a-b")):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(repr(token), hits[0])
                self.assertIn("silently", hits[0])
        hits = self.hyphen_hits("a = 1\nb = 'f(\n x-y) 'g(c-d)\n")
        self.assertEqual(len(hits), 2, hits)
        self.assertTrue(hits[0].startswith("line 3:"), hits)
        # Not quoted calls: whitespace before the paren (the quote takes the name
        # alone and (a-b) is evaluated), a string right after the quote, and a
        # quoted name followed by another call.
        for src in ("x = 'f (a-b)", "x = 'f /**/ (a-b)", "x = 'f\n(a-b)",
                    "x = '\"s\"f(a-b)", "x = 'my?quote \"s\"(a-b)", "x = '` \"s\" (a-b)",
                    "x = ', \"s\" (a-b)", "x = f('g h(a-b))", "x = my?quote(a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_characters_between_the_quote_and_the_form(self):
        # Measured on both releases, all of these are data: a comma with no
        # backquote around it is dropped (',(n-1) => (n - 1)); ! ~ - are prefix
        # operators ('-f(a-b) => (- (f (a - b)))); # $ % ] } are dropped
        # ('#f(a-b) => (f (a - b))); '{f(a-b)} => progn((f (a - b))); @f is a
        # symbol; ,@ and repeated backquotes keep everything quoted.
        for src in ("x = ',(n-1)", "x = ', f(a-b)", "x = '(a , b-c)", "x = '(a ,n-1)",
                    "x = '-f(a-b)", "x = '-(a-b)", "x = '~f(a-b)", "x = '!f(a-b)",
                    "x = '!(a-b)", "x = ' ! f(a-b)", "x = '!'f(a-b)", "x = '#f(a-b)",
                    "x = '$f(a-b)", "x = '%f(a-b)", "x = ']f(a-b)", "x = '}f(a-b)",
                    "x = '{f(a-b)}", "x = '@f(a-b)", "x = '``f(a-b)", "x = '`,@f(a-b)",
                    "x = ',`(a ,(n-1))", "x = '`,'(b-c)", "x = '`'(a-b)", "x = '`',f(a-b)",
                    "x = '`',a\\\\quote(quote a-b)"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn("silently", hits[0])

    def test_string_before_quote_makes_a_plain_list(self):
        # ("s" quote a-b): quote is the second element of a list, not a quote
        # form. A call written after the string, \quote(a-b), still is one.
        for src in ("x = (\"s\" quote a-b)", "x = (\"\"\\quote a-b)", "x = (\"s\" \\quote a-b)",
                    "x = (\"s\"q\\uote a-b)", "x = ( /* \" */ \"s\" quote a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])
        for src in ("x = (\"s\" \\quote(a-b))", "x = ( /* \" */ quote a-b)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_comma_belongs_to_the_nearest_backquote(self):
        # Measured on both releases: a quote does not stop a comma from reaching
        # the backquote around it, so the comma's operand is evaluated:
        #   `(x ',(n-1))        => (x '4)
        #   `(x '(f ,(n-1)))    => (x '(f 4))
        #   `(f 'g(x ,(n-1)))   => (f '(g x 4))
        #   `'(x ,(n-1))        => '(x 4)
        #   `(x '`(y ,,(n-1)))  => (x '`(y ,4))
        for src in ("x = `(x ',(n-1))", "x = `(x '(f ,(n-1)))", "x = `(f 'g(x ,(n-1)))",
                    "x = `'(x ,(n-1))", "x = `(x '`(y ,,(n-1)))", "x = `(x 'f(,(n-1)))",
                    "x = `(x ',@(list n-1))"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])
        # A backquote inside the quote takes the comma itself, so it stays data:
        #   '`(a ,(1+2)) => `(a ,(1 + 2)),  '`,(n-1) => `,(n - 1)
        # and a comma that reaches only the name n leaves the rest quoted:
        #   `(x '(a ,n-1)) => (x '(a (5 - 1))),  `(x '(a ,n b-c)) => (x '(a 5 (b - c)))
        #   `(a ,'(b c-d)) => (a (b (c - d)))
        for src in ("x = '`(a ,(n-1))", "x = '`,(n-1)", "x = '`,f(n-1)", "x = '`(a ,,(n-1))",
                    "x = '`,my?quote(a-b)", "x = `(x '(a ,n-1))", "x = `(x '(a ,n b-c))",
                    "x = `(a ,'(b c-d))"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
        # A quote around the whole template keeps it all data, whatever the
        # inner quote's comma does.
        hits = self.hyphen_hits("x = '(a `(b '(c ,(d-e))))")
        self.assertEqual(len(hits), 1, hits)

    def test_comma_reach_that_cannot_be_measured_is_not_trusted(self):
        # A comma's reach decides whether quoted text is handed back for
        # evaluation, so a guess in either direction can hide data. Where the
        # reach is anything but a plain symbol, list, call or string, every
        # comma in the text is ignored and the quoted data is reported.
        # Measured on both releases: `(x ,{ a '(b ,(n-1)) }) => (x (b ,(n - 1)));
        # with pl->b the identity, `(x ,pl->b('(c ,(n-1)))) => (x (c ,(n - 1)));
        # `(x '(y ,#(n-1))) holds an array whose element is (n - 1).
        for src in ("x = `(x ,{ a '(b ,(n-1)) })", "x = `(x ,pl->b('(c ,(n-1))))",
                    "x = `(x ,pl.b('(c ,(n-1))))", "x = `(x ,pl~>b('(c ,(n-1))))",
                    "x = `(x '(y ,#(n-1)))", "x = `'(,{}(a-b))", "x = `(x ,{y '(,(a-b))})",
                    "x = `(x ,v[quote(,(a-b))])", "x = `('`(,{},(a-b)))",
                    "x = `'(`\\\n,(a-b))", "x = `(,\\\r\n'(,(a-b)))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # The same structure with a plain list is still read exactly.
        self.assertEqual(len(self.hyphen_hits("x = `(x ,(list '(b ,(n-1))))")), 1)
        self.assertEqual(req_check.check_text("x = `(x ',(n-1))", protocol=False), [])

    def test_comma_reaches_a_whole_property_chain(self):
        # -> and ~> bind tighter than the comma, also across whitespace, a
        # comment or a newline. Measured on both releases:
        #   `(x ,pl -> b('(c ,(n-1))))  reads  `(x ,funcall((pl->b) '(c ,(n - 1))))
        # so the inner quote is not under the comma's backquote: its own comma
        # is dropped and (n - 1) is data.
        for src in ("x = `(x ,pl -> b('(c ,(n-1))))", "x = `(x ,pl/**/->b('(c ,(n-1))))",
                    "x = `(x ,pl\n->b('(c ,(n-1))))", "x = `(x ,pl ~> b('(c ,(n-1))))",
                    "x = `(x ,pl->b('(c ,(n-1))))", "x = `(x ,pl.b('(c ,(n-1))))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # Read exactly, a chain does not switch comma skipping off: ',(n-1) in a
        # template that also uses ,o~>name is still evaluated, not reported.
        for src in ("x = defmacro(m (o n) `(x ,o~>name ',(n-1)))",
                    "x = defmacro(m (obj n) `(list ,obj->name '(a ,(n-1))))",
                    "x = defmacro(m (o n) `(x ,o -> name ',(n-1)))",
                    "x = `(x '{a ,(n-1)})"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_quoted_brace_block_is_data(self):
        # Measured on both releases: '{a g(c-d)} => progn(a (g (c - d))),
        # '{x (n-1)} => progn(x (n - 1)), '{x `(y '(z ,(n-1))) } keeps (n - 1).
        for src, count in (("x = '{a g(c-d)}", 1), ("x = '{x (n-1)}", 1), ("x = '{a b-c}", 1),
                           ("x = '{x `(y '(z ,(n-1))) }", 1), ("x = '{f(a-b)}", 1),
                           ("x = foreach(x '{net-a net-b} println(x))", 2),
                           ("x = list('{'(\\()p-8})", 1), ("x = list('{/**/(quote\n\\()q-r})", 1)):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), count)
        self.assertEqual(req_check.check_text("x = {a (n-1)}", protocol=False), [])

    def test_quote_over_a_property_chain_is_data(self):
        # Measured on both releases: 'pl -> b(c-d) => 'funcall((pl->b) (c - d)),
        # 'pl ~> b(c-d) => (pl~>(b (c - d))), 'pl->b->c(d-e) and '`,pl->b(c-d)
        # keep the minus as data. A continuation between - and > still makes ->.
        for src in ("x = 'pl -> b(c-d)", "x = 'pl ~> b(c-d)", "x = 'pl->b->c(d-e)",
                    "x = '`,pl->b(c-d)", "x = 'a.b(c-d)", "x = 'a->b(x)->c(d-e)",
                    "x = `(z '(,'a->b(n-1)))", "x = `(x ,pl -\\\n> b('(c ,(n-1))))",
                    "x = `(x ,pl ~\\\r\n> b('(c ,(n-1))))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # A backquote also takes the whole chain: `pl->b('(c ,(n-1))) =>
        # funcall((pl->b) '(c 4)), so the comma is evaluated.
        for src in ("x = `pl->b('(c ,(n-1)))", "x = 'pl -> b (c-d)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_array_literal_is_data(self):
        # Measured: `(x '(y #(q ,(n-1)))) keeps ,(n - 1) as an array element;
        # neither the array nor a backquote around it evaluates the contents.
        for src in ("x = #(p-1)", "x = list(#(p-1))", "x = `(x '(y #(q ,(n-1))))",
                    "x = `(x '#(a ,(n-1)))", "x = `(x ,#(n-1))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_question_mark_is_a_symbol_character_in_names(self):
        # Measured: '(a?-b) => (a? - b).
        for src in ("x = '(a?-b)", "x = '(?-b)", "x = '(a-?b)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        self.assertEqual(req_check.check_text("x = f(?key a-b)", protocol=False), [])

    def test_line_continuation_inside_the_quote_word(self):
        # Measured: q\<newline>uote(a-b) => (a - b); a continuation between the
        # letters is not there.
        for src in ("x = q\\\nuote(a-b)", "x = (qu\\\note p-3)", "x = (qu\\\r\note p-3)",
                    "x = quote (qu\\\note p-3)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_line_continuation_and_dropped_comma_before_quote(self):
        # A backslash at the end of a line continues it; a comma with no
        # backquote is dropped. (,quote (a-b)) => (a - b), measured.
        for src in ("x = (,quote (a-b))", "x = (quote\\\n a-b)", "x = (quote\\\r\n a-b)",
                    "x = '\\\n (a-b)", "x = '\\\n/**/(a-b)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_quote_over_any_property_chain_is_data(self):
        # Measured on both releases: the quote takes the whole -> ~> . chain
        # whatever its head and members are. '(x)->b(c-d) => 'funcall(((x)->b)
        # (c - d)), '"s"->b(c-d) and '{x}->b(c-d) likewise, 'pl->b(c-d)->'e and
        # 'f1~>`g(c-d) keep (c - d), a continuation inside a member or after the
        # dot changes nothing ('pl->na\<newline>me(c-d) => (pl->name)), and
        # '"s".\'(quotep2-2) => ("s".(\' (quotep2 - 2))). The chain ends where
        # something else begins: list('a->b(c-d)==y) => list(('funcall((a->b)
        # (c - d)) == y)), list('a->b(c-d)[0]) keeps (c - d).
        for src in ("x = '(x)->b(c-d)", "x = '\"s\"->b(c-d)", "x = '{x}->b(c-d)",
                    "x = '#(x)->b(c-d)", "x = '(x)~>b(c-d)", "x = 'pl->b(c-d)->'e",
                    "x = 'f1~>`g(c-d)", "x = 'pl->na\\\nme(c-d)", "x = 'a.\\\nb(c-d)",
                    "x = 'a.\nb(c-d)", "x = 'a. b(c-d)", "x = '\"s\".\\'(quotep2-2)",
                    "x = 'a->b(c-d)==y", "x = 'a->b(c-d)[0]", "x = '-a->b(c-d)",
                    "x = '$1->{(quote\\-x p6-6 let)}"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # A ' glued after the chain is a read error (list('a->b(c-d)'x),
        # list('a.b(c-d)'x)); the request fails either way, and the quoted
        # (c - d) is still reported.
        for src in ("x = list('a->b(c-d)'x)", "x = list('a.b(c-d)'x)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # A comma takes the whole chain too, so a quote at its head stays data
        # once the comma has handed it back: `'(,'()->b(n-1)) => `'(,'funcall(
        # (nil->b) (n - 1))), measured, and the same with "s" or (f x) at the head.
        for src in ("x = `'(,'()->b(n-1))", "x = `'(,'\"s\"->b(n-1))",
                    "x = `(z '(y ,'(f x)->b(n-1)))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_number_left_of_the_operator_is_data_too(self):
        # Measured: '(1-a) => (1 - a), '(x 1.5-a) => (x (1.5 - a)), 0x1F, 10k
        # (a scale factor, 10000), 1e3 and 1a (atto) all read as numbers and the
        # operator after them is data like any other. 1e-3, 1.5e+3 and 2E-6 are
        # single floats, not a subtraction.
        for src, token in (("x = '(1-a)", "1-a"), ("x = quote(1-e)", "1-e"),
                           ("x = '(x 1.5-a)", "1.5-a"), ("x = '(x 0x1F-a)", "0x1F-a"),
                           ("x = '(x 10k-a)", "10k-a"), ("x = '(x 1e3-a)", "1e3-a"),
                           ("x = '(x 1e-3-a)", "1e-3-a"), ("x = '(x .5-a)", ".5-a"),
                           ("x = '(1-2)", "1-2"), ("x = '(x -1+a)", "1+a")):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(repr(token), hits[0])
        for src in ("x = '(x 1e-3)", "x = '(x 1.5e+3 2E-6)", "x = '(x 1.e3 0x1e)",
                    "x = list(1-a)", "x = '1-a"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_at_sign_starts_a_name(self):
        # Measured: '(x @a-b) => (x (\@a - b)) and '(a-@b) => (a - \@b); an @
        # anywhere else in a name is a read error, so the request fails loudly.
        for src in ("x = '(x @a-b)", "x = '(a-@b)", "x = #(@f-1)", "x = 'a.(@f-3)"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        hits = self.hyphen_hits("x = '@f-1")
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("arithmetic form", hits[0])

    def test_what_a_glued_paren_or_bracket_belongs_to(self):
        # Measured: an index stays inside the quote (list('v[n-1]) =>
        # list('v[(n - 1)])), a continuation between # and ( still makes an
        # array, and (#quote a-b) and (quote,(a-b)) are still quote forms.
        for src in ("x = list('v[n-1])", "x = list('f(x)[n-1])", "x = list('(x)[n-1])",
                    "x = #\\\n(p-1)", "x = (#quote a-b)", "x = (quote,(a-b))",
                    "x = (quote !a-b)", "x = list(' #f(a-b))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # A glued ( after a call, list or { } is a new element, a dropped comma
        # splits a call, # ( is a dropped # and a list, quote followed by an
        # operator is arithmetic ((quote/(a-b)) => (quote / (a - b))), and with
        # no backquote ,@quote is @quote: (,@quote a-b) => (\@quote (a - b)),
        # list(,@quote(a-b)) => list((\@quote (a - b))), all measured.
        for src in ("x = list('f(x)(a-b))", "x = list('(x)(a-b))", "x = list('{x}(a-b))",
                    "x = list('f,(a-b))", "x = list(# (a-b))", "x = (quote/(a-b))",
                    "x = (,@quote a-b)", "x = list(,@quote(a-b))", "x = list('a ,(b-c))",
                    "x = `(,quote (a-b))"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])
        # Inside a backquote ,@ is a real comma, so ,@quote( ) is still a quote
        # form: `(x ',@q\uote(a-b)) => `(x ',@'(a - b)), measured.
        for src in ("x = `(x ',@q\\uote(a-b))", "x = `',@q\\uote(a-b)", "x = `(x ,@quote(a-b))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)

    def test_minus_after_quote_in_a_list(self):
        # Measured: a - with space before and none after is a sign and starts
        # the next element: list(a -b) => list(a (- b)), (quote -a-b) =>
        # '((- a) - b), (quote -(a-b)) => '(- (a - b)). A spaced -, a glued one
        # and + are arithmetic: (quote - a-b) => (quote - a - b), (quote +a-b) =>
        # ((quote + a) - b). Stray closers after the comma are dropped too:
        # (,}quote (p-4)) => '(p - 4).
        for src in ("x = (quote -a-b)", "x = (quote\n-a-b)", "x = (quote -(a-b))",
                    "x = (quote -\"s\" a-b)", "x = (,}quote (p-4))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        for src in ("x = (quote - a-b)", "x = (quote +a-b)", "x = (quote-a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_ignored_characters_do_not_split_a_name_from_its_operator(self):
        # Measured on both releases: the reader drops $ % # and an unmatched }
        # with only a warning ("illegal character '$' ignored", "extra '}'
        # ignored"), so they do not separate what is around them:
        # '(a$-b) '(a#-b) '(a}-b) '(a-%b) '(1$-a) => (a - b) / (1 - a),
        # 'a$-b => ('a - b), list('f$(c-d)) list('f}(c-d)) => list('(f (c - d))).
        for src, token in (("x = '(a$-b)", "a$-b"), ("x = '(a%-b)", "a%-b"),
                           ("x = '(a#-b)", "a#-b"), ("x = '(a}-b)", "a}-b"),
                           ("x = '(a-$b)", "a-$b"), ("x = '(a-}}b)", "a-}}b"),
                           ("x = '(1$-a)", "1$-a"), ("x = '(a$}-b)", "a$}-b")):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
                self.assertIn(repr(token), hits[0])
                self.assertIn("silently", hits[0])
        hits = self.hyphen_hits("x = 'a$-b")
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("arithmetic form", hits[0])
        for src in ("x = list('f$(c-d))", "x = list('f%(c-d))", "x = list('f}(c-d))",
                    "x = list('f}$(c-d))", "x = list('a->b$(c-d))", "x = list('f$\\\n(c-d))"):
            with self.subTest(src=src):
                self.assertEqual(len(self.hyphen_hits(src)), 1)
        # Whitespace on either side still separates: '(a $-b) and '(a$ -b) =>
        # (a (- b)), list('f $(c-d)) and list('f$ (c-d)) => list('f (c - d)).
        # (quote}/(a-b)) => (quote / (a - b)) stays arithmetic.
        for src in ("x = '(a $-b)", "x = '(a$ -b)", "x = list('f $(c-d))",
                    "x = list('f$ (c-d))", "x = (quote}/(a-b))", "x = list(a$-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_deep_nesting_does_not_recurse(self):
        # The reader walks brackets with its own stack: thousands of levels are
        # read like two.
        deep = "x = '" + "(" * 5000 + "a-b" + ")" * 5000
        self.assertEqual(len(self.hyphen_hits(deep)), 1)
        quotes = "x = " + "'`," * 3000 + "(a-b)"
        self.assertEqual(len(self.hyphen_hits(quotes)), 1)

    def test_backslash_escapes_parens_strings_and_comments(self):
        # Measured on both releases: outside strings a backslash puts the next
        # character into the symbol. '(a \( b), '(a \; b) and '(a \" b) each have
        # three elements, q\uote(a-b) => (a - b), and \'f(a-b) calls the function
        # named 'f, so its argument is evaluated.
        for src in ("x = '(a \\( b)", "x = '(a \\) b)", "x = '(a \\; b) y-z",
                    "x = '(a \\\" b)", "x = \\'f(a-b)", "x = \\'(a-b)",
                    "x = list(\\(quote a-b)", "x = (\\(quote a-b)"):
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])
        # A name may itself hold escapes: a\ b is one symbol, so '(a\ b-c) is
        # (a\ b - c), data like any other quoted name with an operator.
        for src in ("x = '(x \\\" b-c)", "x = '\\((\\)f(a-b))", "x = q\\uote(a-b)",
                    "x = (q\\uote a-b)", "x = qu\\o\\te(a-b)", "x = '(a\\ b-c)",
                    "x = '(x\\(a-b)", "x = '(\\a-b)", "x = '(a-b\\ c)"):
            with self.subTest(src=src):
                hits = self.hyphen_hits(src)
                self.assertEqual(len(hits), 1, hits)
        # An escaped paren no longer counts toward the balance, in either direction.
        probs = req_check.check_text("x = foo(a\\)", protocol=False)
        self.assertTrue(any("paren depth" in p for p in probs), probs)

    def test_backquote_inside_a_quoted_list_is_still_data(self):
        # '(a `(b c-d)) => ((a `(b (c - d)))): the outer quote keeps all of it as
        # data, so c-d is a silent (c - d) like any other quoted name.
        hits = self.hyphen_hits("x = '(a `(b c-d))")
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("'c-d'", hits[0])

    def test_nested_quote_is_reported_once(self):
        hits = self.hyphen_hits("x = '(a '(b c-d) 'e-f ' g-h)")
        self.assertEqual(len(hits), 3, hits)
        self.assertEqual(sum("'c-d'" in h for h in hits), 1, hits)
        self.assertEqual(sum("\"'e-f\"" in h for h in hits), 1, hits)
        self.assertEqual(sum("\"'g-h\"" in h for h in hits), 1, hits)

    def test_escaped_strings_and_comments_are_not_flagged(self):
        for src in self.NOT_FLAGGED:
            with self.subTest(src=src):
                self.assertEqual(req_check.check_text(src, protocol=False), [])

    def test_line_number_points_at_the_source_line(self):
        hits = self.hyphen_hits("a = 1\n; 'x-y\nb = 'no-form\nc = '(p\n q-r)\n")
        self.assertEqual(len(hits), 2, hits)
        self.assertTrue(hits[0].startswith("line 3:"), hits)
        self.assertTrue(hits[1].startswith("line 5:"), hits)

    def test_wrapped_request_is_rejected(self):
        d = self.make_iodir()
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("x = 'no-form", iodir=d, send=False)
        self.assertIn("req_check rejected", str(cm.exception))
        self.assertIn("'no-form", str(cm.exception))


# ============================================================ channel safety

class ChannelSafety(SafeTestCase):

    def test_reject_does_not_touch_the_channel(self):
        d = self.make_iodir()
        for name, body in (("req.il", "queued"), ("resp.txt", "unread"),
                           ("resp.done", "7"), ("seq.counter", "7")):
            with open(os.path.join(d, name), "w") as fh:
                fh.write(body)
        before = sorted(os.listdir(d)), slurp(os.path.join(d, "seq.counter"))
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("(if(a b c))", iodir=d, send=False)
        self.assertIn("req_check rejected", str(cm.exception))
        after = sorted(os.listdir(d)), slurp(os.path.join(d, "seq.counter"))
        self.assertEqual(before, after, "a rejected request must not touch the IO directory")

    def test_bad_timeout_is_not_sent_and_touches_nothing(self):
        # NaN/inf reached Lock.acquire and raised ValueError/OverflowError.
        d = self.make_iodir()
        with open(os.path.join(d, "seq.counter"), "w") as fh:
            fh.write("7")
        before = sorted(os.listdir(d)), slurp(os.path.join(d, "seq.counter"))
        for bad in (float("nan"), float("inf"), float("-inf"), 0, -1, 86401, "abc", None):
            with self.assertRaises(allegro_eval.BridgeError, msg=repr(bad)) as cm:
                allegro_eval.evaluate('list("pong")', iodir=d, send=False, timeout=bad)
            self.assertTrue(str(cm.exception).startswith("NOT SENT:"), repr(bad))
        after = sorted(os.listdir(d)), slurp(os.path.join(d, "seq.counter"))
        self.assertEqual(before, after, "an invalid timeout must not touch the IO directory")

    def test_live_dir_refused_under_test_env(self):
        live = r"C:\SPB_Data\ccbridge_offline_guard_probe"
        # The guard itself first, outside subTest: if it is broken, stop here
        # before any call below could reach the disk.
        with self.assertRaises(bridge_io.LiveDirRefused):
            bridge_io.guard_path(live)
        with self.assertRaises(bridge_io.LiveDirRefused):
            bridge_io.guard_path(allegro_eval.IO_DIR)
        calls = [
            lambda: bridge_io.remove_with_retry(os.path.join(live, "req.il")),
            lambda: bridge_io.read_state(os.path.join(live, "poller.state"), "X"),
            lambda: bridge_io.holders(os.path.join(live, "req.il")),
            lambda: bridge_io.load_client_state(live),
            lambda: bridge_io.sweep_tmp(live, "req-"),
            lambda: bridge_io.atomic_write(live, "req.il", "t", "x.tmp"),
            lambda: bridge_io.client_lock(live, 0).__enter__(),
            lambda: bridge_io.guard_path(r"c:\spb_data"),
        ]
        for i, call in enumerate(calls):
            with self.subTest(i):
                with self.assertRaises(bridge_io.LiveDirRefused):
                    call()
        with self.assertRaises(bridge_io.LiveDirRefused):
            allegro_eval.evaluate("t", send=False, timeout=0.1)     # default iodir is live

    def test_guard_is_off_without_the_env(self):
        with mock.patch.dict(os.environ, {"CCBRIDGE_TEST": "0"}):
            bridge_io.guard_path(r"C:\SPB_Data\anything")        # no raise, no disk access

    def test_base_disables_the_outside_world(self):
        with self.assertRaises(AssertionError):
            allegro_eval.find_sendcmd()
        with self.assertRaises(AssertionError):
            allegro_eval.subprocess.run(["cmd"])
        with self.assertRaises(AssertionError):
            bridge_io.subprocess.Popen(["cmd"])
        self.assertEqual(bridge_io.running_allegro(), self.procs)


# ============================================================ atomic write / lock

class AtomicWriteAndLock(FakeCase):

    def test_atomic_write_never_partial(self):
        d = self.make_iodir()
        final = os.path.join(d, "req.il")
        bodies = [(chr(65 + i % 26) * 65536) for i in range(200)]
        seen_bad = []
        done = threading.Event()

        def reader():
            while not done.is_set():
                try:
                    with open(final, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                if len(data) != 65536 or data != data[:1] * 65536:
                    seen_bad.append(len(data))      # empty counts: the file always exists

        bridge_io.atomic_write(d, "req.il", "Z" * 65536, "req-first.tmp")
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        for i, body in enumerate(bodies):
            bridge_io.atomic_write(d, "req.il", body, f"req-{os.getpid()}-{i}.tmp", budget_s=5)
        done.set()
        t.join(5)
        self.assertEqual(seen_bad, [], "a reader saw a partial request")
        self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])

    def test_atomic_write_refused_removes_tmp(self):
        d = self.make_iodir()
        final = os.path.join(d, "req.il")
        with open(final, "w") as fh:
            fh.write("held")
        with open(final, "rb"):
            with self.assertRaises(bridge_io.WriteRefused) as cm:
                bridge_io.atomic_write(d, "req.il", "new", "req-1-x.tmp", budget_s=0.2)
        self.assertTrue(any(pid == os.getpid() for pid, _ in cm.exception.holders)
                        or cm.exception.holders == [])
        self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])

    def test_client_lock_serializes_processes(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(2, mp_context=ctx) as pool:
            futs = [pool.submit(__import__("_workers").eval_many, d, 20) for _ in range(2)]
            results = [f.result(timeout=180) for f in futs]
        flat = [r for rs in results for r in rs]
        self.assertEqual(len(flat), 40)
        for seq, status, result in flat:
            self.assertEqual(status, "ok", result)
            self.assertIn(f'"{seq}"', result, "every result is matched to its own seq")
        counters = sorted(int(seq.split("-")[0]) for seq, _, _ in flat)
        self.assertEqual(counters, list(range(1, 41)), "unique, gap-free counters")
        for rs in results:
            mine = [int(s.split("-")[0]) for s, _, _ in rs]
            self.assertEqual(mine, sorted(mine), "each client's seqs increase")
        self.assertEqual(fake.counter, 40, "every request ran exactly once")

    def test_killed_holder_frees_the_lock_at_once(self):
        d = self.make_iodir()
        flag = os.path.join(d, "holding.flag")
        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(target=__import__("_workers").hold_lock, args=(d, flag, 60))
        proc.start()
        self.addCleanup(proc.kill)
        deadline = time.time() + 60
        while not os.path.exists(flag) and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(flag), "holder never took the lock")
        with self.assertRaises(bridge_io.LockBusy):
            with bridge_io.client_lock(d, 0.2):
                pass
        proc.kill()
        proc.join(10)
        t0 = time.monotonic()
        with bridge_io.client_lock(d, 5):
            pass
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_lock_busy_reports_holder_and_writes_nothing(self):
        d = self.make_iodir()
        with open(os.path.join(d, "seq.counter"), "w") as fh:
            fh.write("41")
        flag = os.path.join(d, "holding.flag")
        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(target=__import__("_workers").hold_lock, args=(d, flag, 60))
        proc.start()
        self.addCleanup(proc.kill)
        deadline = time.time() + 60
        while not os.path.exists(flag) and time.time() < deadline:
            time.sleep(0.05)
        with mock.patch.object(allegro_eval, "LOCK_WAIT_MIN", 0.5):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.1)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT SENT: another ccbridge client"), msg)
        self.assertIn(f"last recorded holder (unverified): pid={proc.pid}", msg)
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))
        self.assertEqual(slurp(os.path.join(d, "seq.counter")), "41")

    def test_unopenable_lock_is_not_sent(self):
        d = self.make_iodir()
        os.mkdir(os.path.join(d, "client.lock"))           # a directory: open() fails
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("t", iodir=d, send=False, timeout=0.1)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT SENT: client.lock could not be opened"), msg)
        self.assertRegex(msg, r"Errno|WinError|denied", "the OS error is quoted")
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))

    def test_holder_text_is_parsed_strictly(self):
        good = bridge_io.parse_holder(b"pid=123 since=1789000000 prog=mcp_server.py\n")
        self.assertTrue(good.startswith("last recorded holder (unverified): pid=123"), good)
        for bad in (b"pid=12; rm since=1 prog=x", b"pid=1 since=1 prog=a\x07b",
                    b"\xff\xfe", b"", b"pid=" + b"9" * 40 + b" since=1 prog=x"):
            with self.subTest(bad[:12]):
                self.assertEqual(bridge_io.parse_holder(bad),
                                 "last recorded holder (unverified): unreadable")

    def test_in_process_threads_are_serialized(self):
        d = self.make_iodir()
        with bridge_io.client_lock(d, 1):
            box = []
            t = threading.Thread(target=lambda: box.append(self._try_lock(d)))
            t.start()
            t.join(5)
        self.assertEqual(box, ["busy"])

    @staticmethod
    def _try_lock(d):
        try:
            with bridge_io.client_lock(d, 0.2):
                return "got"
        except bridge_io.LockBusy:
            return "busy"


# ============================================================ request lifecycle

class Lifecycle(FakeCase):

    def test_round_trip_ok_error_output(self):
        d = self.make_iodir()
        self.start_fake(d, "v2")
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["result"], f'("{res["seq"]}" 1)')
        self.assertRegex(res["seq"], r"^\d+-[0-9a-f]{8}$")
        self.assertEqual((res["bridge"], res["capture"], res["warnings"]), ("2", "yes", []))
        err = allegro_eval.evaluate("error", iodir=d, send=False, timeout=10)
        self.assertEqual((err["status"], err["result"]), ("error", "see OUTPUT section"))
        self.assertIn("undefined function", err["output"])
        out = allegro_eval.evaluate("print:hello", iodir=d, send=False, timeout=10)
        self.assertEqual(out["output"].strip(), "hello")
        self.assertEqual(sorted(os.listdir(d)),
                         ["client.lock", "owner.lock", "poller.state", "seq.counter"],
                         "no req.il, resp.*, run-*, own-* or tmp left behind")

    def test_t8_timeout_is_not_run_with_full_seq(self):
        # Replaces an earlier test that checked the timeout verdict carries the real seq.
        d = self.make_iodir()
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate('list("pong")', iodir=d, send=False, timeout=0.2)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT RUN:"), msg)
        seq = seq_in(msg)
        self.assertRegex(seq, r"^\d+-[0-9a-f]{8}$")
        self.assertIn(seq, msg.splitlines()[0])
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))
        self.assertEqual([n for n in os.listdir(d) if n.startswith("req-")], [])

    def test_withdraw_before_claim_never_runs_later(self):
        d = self.make_iodir()
        self.short_linger()
        fake = self.start_fake(d, "v2", armed=False)
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.3)
        self.assertTrue(str(cm.exception).startswith("NOT RUN:"))
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))
        fake.armed = True
        time.sleep(0.5)
        self.assertEqual(fake.counter, 0, "a withdrawn request ran")

    def test_claimed_no_reply_and_late_reply_never_misattributed(self):
        d = self.make_iodir()
        self.short_linger()
        fake = self.start_fake(d, "v2")
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("sleep:2", iodir=d, send=False, timeout=0.5)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("CLAIMED, NO REPLY:"), msg)
        self.assertRegex(msg.splitlines()[0], r"run-\d+-\d+\.il")
        self.assertNotIn("NOT RUN", msg)
        slow = seq_in(msg)
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        self.assertNotEqual(res["seq"], slow)
        self.assertIn(res["seq"], res["result"])
        self.assertIn(slow, fake.responses, "the slow request did answer, late")

    def test_race_at_the_timeout_boundary_is_never_misreported(self):
        d = self.make_iodir()
        self.short_linger(0.5)
        fake = self.start_fake(d, "v2")
        for delay in (0.25, 0.3, 0.35, 0.4, 0.45):
            with self.subTest(delay=delay):
                fake.claim_delay = delay
                try:
                    res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.3)
                    verdict, seq = "ok", res["seq"]
                except allegro_eval.BridgeError as exc:
                    verdict, seq = str(exc).split(":", 1)[0], seq_in(str(exc))
                time.sleep(delay + 0.3)
                ran = any(s == seq for s, _ in fake.executed)
                if verdict == "NOT RUN":
                    self.assertFalse(ran, "reported NOT RUN but it ran")
                if ran:
                    self.assertIn(verdict, ("ok", "CLAIMED, NO REPLY"))

    def test_linger_returns_a_late_response(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        fake.respond_delay = 1.0
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.3)
        self.assertEqual(res["status"], "ok")
        self.assertIn(res["seq"], res["result"])
        self.assertTrue(any("after the" in w for w in res["warnings"]), res["warnings"])

    def test_orphan_held_is_not_sent_and_counter_stays(self):
        d = self.make_iodir()
        req = os.path.join(d, "req.il")
        with open(os.path.join(d, "seq.counter"), "w") as fh:
            fh.write("7")
        with open(req, "w") as fh:
            fh.write('ccBridgeSeq = "old"\nt\n')
        t0 = time.monotonic()
        with open(req, "rb"):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=5)
        self.assertLess(time.monotonic() - t0, 2.5 + 1.0)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT SENT: an earlier req.il"), msg)
        self.assertTrue(f"pid {os.getpid()}" in msg or "holder unknown" in msg, msg)
        self.assertEqual(slurp(os.path.join(d, "seq.counter")), "7")

    def test_orphan_that_can_be_removed_is_replaced(self):
        d = self.make_iodir()
        with open(os.path.join(d, "req.il"), "w") as fh:
            fh.write('ccBridgeSeq = "old"\nt\n')
        self.start_fake(d, "v2", armed=True)
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")

    def test_no_allegro_found_is_not_fatal(self):
        d = self.make_iodir()
        self.start_fake(d, "v2")
        done = subprocess.CompletedProcess(["x"], 0, stdout="No Allegro found\n", stderr="")
        with mock.patch("allegro_eval.find_sendcmd", lambda *_: "fake_sendcmd.exe"), \
                mock.patch.object(allegro_eval.subprocess, "run", lambda *a, **k: done,
                                  create=True):
            res = allegro_eval.evaluate("count", iodir=d, send=True, timeout=10)
        self.assertEqual(res["status"], "ok")
        self.assertIn("No Allegro found", res["trigger"])

    def test_no_allegro_found_goes_into_the_diagnosis(self):
        d = self.make_iodir()
        self.short_linger()
        done = subprocess.CompletedProcess(["x"], 0, stdout="No Allegro found\n", stderr="")
        with mock.patch("allegro_eval.find_sendcmd", lambda *_: "fake_sendcmd.exe"), \
                mock.patch.object(allegro_eval.subprocess, "run", lambda *a, **k: done,
                                  create=True):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate("count", iodir=d, send=True, timeout=0.3)
        self.assertTrue(str(cm.exception).startswith("NOT RUN:"))
        self.assertIn("reported 'No Allegro found'", str(cm.exception))

    def test_old_writer_vs_v2_claim(self):
        # An old client writes req.il in place, in two chunks. The v2 claim
        # (rename) cannot take a file that is still open, so the request runs
        # once, whole.
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        text = allegro_eval.wrap("count", "old-1", legacy=True)
        half = len(text) // 2
        with open(os.path.join(d, "req.il"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text[:half])
            fh.flush()
            time.sleep(0.3)
            fh.write(text[half:])
            fh.flush()
            time.sleep(0.2)
        deadline = time.time() + 5
        while fake.counter == 0 and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
        self.assertEqual(fake.executed, [("old-1", "count")])

    def test_per_frame_seq(self):
        # The answer carries the seq parsed from the claimed file, even
        # when a nested request overwrote the global while this one ran.
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        res = allegro_eval.evaluate("nest", iodir=d, send=False, timeout=10)
        self.assertEqual(fake.global_seq, "nested-9", "the global really was overwritten")
        self.assertEqual(fake.responses[-1], res["seq"])

    def test_unsafe_seq_is_answered_as_invalid(self):
        # A seq that is not [-0-9A-Za-z]{1,40} is never echoed back.
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        with open(os.path.join(d, "req.il"), "w", newline="\n") as fh:
            fh.write('ccBridgeSeq = "a b\\nstatus: ok"\nor( errset( setq( ccBridgeRaw progn(\n'
                     "t\n)) t) setq( ccBridgeRaw 'ccBridgeReqError))\n")
        deadline = time.time() + 5
        while not fake.responses and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(fake.responses, ["invalid"])

    def test_keyboard_interrupt_withdraws(self):
        d = self.make_iodir()
        self.start_fake(d, "v2", armed=False)

        def interrupted(*_a, **_k):
            raise KeyboardInterrupt
        with mock.patch.object(allegro_eval, "_wait_response", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=5)
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")),
                         "an interrupted client left its request behind")
        self.assertEqual(allegro_eval._INFLIGHT, {})

    def test_abandon_inflight_withdraws(self):
        d = self.make_iodir()
        data = bridge_io.atomic_write(d, "req.il", allegro_eval.wrap("t", "3-00000000"),
                                      "req-1-3.tmp")
        allegro_eval._register(d, "3-00000000", hashlib.sha256(data).hexdigest())
        out = allegro_eval.abandon_inflight()
        self.assertEqual([v.kind for v in out], ["NOT RUN"])
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))

    def test_mcp_shutdown_hook_withdraws(self):
        d = self.make_iodir()
        data = bridge_io.atomic_write(d, "req.il", allegro_eval.wrap("t", "4-00000000"),
                                      "req-1-4.tmp")
        allegro_eval._register(d, "4-00000000", hashlib.sha256(data).hexdigest())
        mcp_server._withdraw_on_exit()
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))

    def test_capture_no_adds_a_warning(self):
        d = self.make_iodir()
        parsed = allegro_eval.parse_response(
            "CCBRIDGE/1\nseq: 1-00000000\nstatus: ok\nbridge: 2\nclaim: 1-1\ncapture: no\n"
            "---OUTPUT---\n\n---RESULT---\nt\n---END---\n")
        res = allegro_eval._finish(d, "1-00000000", "0" * 64, parsed, "", [])
        self.assertTrue(any("capture" in w for w in res["warnings"]))


# ============================================================ withdraw details

class Withdraw(FakeCase):

    def install(self, d, seq, code="t"):
        data = bridge_io.atomic_write(d, "req.il", allegro_eval.wrap(code, seq), "req-t.tmp")
        return hashlib.sha256(data).hexdigest()

    def test_absent_goes_to_the_claim_scan(self):
        d = self.make_iodir()
        seq = "5-0123abcd"
        digest = self.install(d, seq)
        os.rename(os.path.join(d, "req.il"), os.path.join(d, "run-1789-3.il"))
        v = allegro_eval.withdraw(d, seq, digest, linger=0)
        self.assertEqual(v.kind, "CLAIMED, NO REPLY")
        self.assertIn("run-1789-3.il", v.text)
        os.remove(os.path.join(d, "run-1789-3.il"))
        write_state_file(d, last_seq=seq, last_claim="1789-3")
        v = allegro_eval.withdraw(d, seq, digest, linger=0)
        self.assertEqual(v.kind, "CLAIMED, NO REPLY")
        self.assertIn("poller.state (unverified)", v.text)
        os.remove(os.path.join(d, "poller.state"))
        v = allegro_eval.withdraw(d, seq, digest, linger=0)
        self.assertEqual(v.kind, "UNKNOWN")
        self.assertTrue(v.text.startswith("UNKNOWN:"))

    # With v1 SKILL, load(req.il) may already
    # have returned (the request ran) while req.il is still on disk.
    def test_v1_fresh_out_tmp_is_never_not_run(self):
        d = self.make_iodir()
        seq = "7-0123abcd"
        since = time.time() - 1.0
        digest = self.install(d, seq)
        with open(os.path.join(d, "out.tmp"), "w") as fh:        # v1 opened it for this request
            fh.write("")
        v = allegro_eval.withdraw(d, seq, digest, linger=0, since=since)
        self.assertEqual(v.kind, "CLAIMED, NO REPLY")
        self.assertIn("v1", v.text)
        self.assertTrue(os.path.exists(os.path.join(d, "req.il")),
                        "req.il must be left for v1 to remove")

    def test_v1_out_tmp_appearing_during_remove_is_unknown(self):
        d = self.make_iodir()
        seq = "8-0123abcd"
        since = time.time() - 1.0
        digest = self.install(d, seq)

        def racing_remove(path, budget):
            # v1 opens out.tmp and finishes load() between our check and our delete
            with open(os.path.join(d, "out.tmp"), "w") as fh:
                fh.write("")
            os.remove(path)
            return "removed", ""
        with mock.patch.object(bridge_io, "remove_with_retry", racing_remove):
            v = allegro_eval.withdraw(d, seq, digest, linger=0, since=since)
        self.assertEqual(v.kind, "UNKNOWN")
        self.assertIn("may have run", v.text)

    def test_stale_out_tmp_does_not_block_not_run(self):
        d = self.make_iodir()
        seq = "9-0123abcd"
        out = os.path.join(d, "out.tmp")
        with open(out, "w") as fh:                               # left by a crashed session
            fh.write("")
        old = time.time() - 3600
        os.utime(out, (old, old))
        since = time.time()
        digest = self.install(d, seq)
        v = allegro_eval.withdraw(d, seq, digest, linger=0, since=since)
        self.assertEqual(v.kind, "NOT RUN")
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")))

    def test_absent_during_remove_is_never_not_run(self):
        d = self.make_iodir()
        seq = "6-0123abcd"
        digest = self.install(d, seq)
        with mock.patch.object(bridge_io, "remove_with_retry", lambda *a, **k: ("absent", "")):
            v = allegro_eval.withdraw(d, seq, digest, linger=0)
        self.assertNotEqual(v.kind, "NOT RUN")

    def test_held_is_unknown_and_may_still_run(self):
        d = self.make_iodir()
        seq = "7-0123abcd"
        digest = self.install(d, seq)
        with mock.patch.object(allegro_eval, "REMOVE_BUDGET", 0.2):
            with open(os.path.join(d, "req.il"), "rb"):
                v = allegro_eval.withdraw(d, seq, digest, linger=0)
        self.assertEqual(v.kind, "UNKNOWN")
        self.assertIn("it may still run once the holder lets go", v.text.lower())

    def test_two_clients_same_counter_hash_decides(self):
        # A and B both got counter 5. req.il now holds B's request. A's
        # withdraw must leave it alone and must not claim NOT RUN.
        d = self.make_iodir()
        digest_a = hashlib.sha256(allegro_eval.wrap("t", "5-aaaaaaaa").encode()).hexdigest()
        self.install(d, "5-bbbbbbbb")
        v = allegro_eval.withdraw(d, "5-aaaaaaaa", digest_a, linger=0)
        self.assertNotEqual(v.kind, "NOT RUN")
        self.assertTrue(os.path.exists(os.path.join(d, "req.il")), "B's request was removed")
        # Same first line, different body: still not ours.
        with open(os.path.join(d, "req.il"), "w", newline="\n") as fh:
            fh.write('ccBridgeSeq = "5-aaaaaaaa"\nsomething else\n')
        v = allegro_eval.withdraw(d, "5-aaaaaaaa", digest_a, linger=0)
        self.assertNotEqual(v.kind, "NOT RUN")
        self.assertTrue(os.path.exists(os.path.join(d, "req.il")))

    def test_resp_done_needs_our_seq_and_end_marker(self):
        d = self.make_iodir()
        seq = "8-0123abcd"
        full = (f"CCBRIDGE/1\nseq: {seq}\nstatus: ok\nbridge: 2\nclaim: 1-1\ncapture: yes\n"
                "---OUTPUT---\n\n---RESULT---\nt\n---END---\n")

        def put(resp, done):
            with open(os.path.join(d, "resp.txt"), "w", newline="\n") as fh:
                fh.write(resp)
            with open(os.path.join(d, "resp.done"), "w", newline="\n") as fh:
                fh.write(done)

        put(full.replace("---END---\n", ""), seq + "\n")
        self.assertIsNone(allegro_eval._take_response(d, seq, {}), "no ---END---")
        put(full.replace(seq, "8-ffffffff"), seq + "\n")
        self.assertIsNone(allegro_eval._take_response(d, seq, {}), "resp.txt seq differs")
        put(full, seq)
        self.assertIsNone(allegro_eval._take_response(d, seq, {}), "marker still being written")
        self.assertTrue(os.path.exists(os.path.join(d, "resp.done")))
        put(full, "8-0123abc\n")
        self.assertIsNone(allegro_eval._take_response(d, seq, {}), "prefix of our seq")
        self.assertFalse(os.path.exists(os.path.join(d, "resp.done")), "foreign marker removed")
        put(full, seq + "\n")
        self.assertEqual(allegro_eval._take_response(d, seq, {})["seq"], seq)

    def test_mismatched_done_that_cannot_be_removed_does_not_raise(self):
        d = self.make_iodir()
        self.short_linger()
        self.start_fake(d, "v2", armed=False)
        done = os.path.join(d, "resp.done")
        with open(done, "w", newline="\n") as fh:
            fh.write("99-deadbeef\n")
        with open(done, "rb"):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.5)
        self.assertTrue(str(cm.exception).startswith("NOT RUN:"))


# ============================================================ v1 compatibility

class V1Compat(FakeCase):

    def test_v1_stop_detected_and_reported(self):
        d = self.make_iodir()
        self.short_linger()
        fake = self.start_fake(d, "v1")
        fake.hold_req_on_delete = 0.5
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        self.assertTrue(any("v1 stops its poller" in w for w in res["warnings"]), res["warnings"])
        self.assertTrue(any("Leftover req.il: removed" in w for w in res["warnings"]))
        self.assertFalse(fake.armed, "the fake v1 did stop")
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")), "leftover removed")
        note = json.loads(slurp(os.path.join(d, "client.state.json")))["v1_stop"]
        self.assertEqual(note["seq"], res["seq"])
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.5)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT RUN:"), msg)
        self.assertIn(f"v1 stopped its poller after seq {res['seq']}", msg)
        self.assertIn("IS loaded", msg)
        self.assertNotIn("not loaded", msg)
        # ccbridgewatch typed by hand: the next answer clears the note.
        fake.hold_req_on_delete = 0
        fake.armed = True
        allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertNotIn("v1_stop", bridge_io.load_client_state(d))

    def test_incident_repro_v1_with_new_wrapper_never_stops(self):
        # 2026-09-18: a runtime error unwound out of load(), the handle leaked,
        # v1 could not delete req.il and stopped. The v2 wrapper keeps the
        # error inside the request, so v1 keeps running.
        d = self.make_iodir()
        fake = self.start_fake(d, "v1")
        fake.leak_on_error = True
        for _ in range(5):
            err = allegro_eval.evaluate("error", iodir=d, send=False, timeout=10)
            self.assertEqual(err["status"], "error")
            ok = allegro_eval.evaluate('list("pong")', iodir=d, send=False, timeout=10)
            self.assertEqual(ok["status"], "ok")
            self.assertEqual(ok["warnings"], [])
        self.assertTrue(fake.armed)
        self.assertEqual(fake.messages, [])

    def test_incident_repro_v1_with_legacy_wrapper_is_detected(self):
        d = self.make_iodir()
        self.short_linger()
        fake = self.start_fake(d, "v1")
        fake.leak_on_error = True
        res = allegro_eval.evaluate("error", iodir=d, send=False, timeout=10, legacy_wrap=True)
        self.assertEqual(res["status"], "error")
        self.assertTrue(any("still held" in w for w in res["warnings"]), res["warnings"])
        self.assertFalse(fake.armed)
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.5)
        self.assertTrue(str(cm.exception).startswith("NOT SENT:"), str(cm.exception))

    def test_v2_survives_leaks_and_held_claims(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        fake.leak_on_error = True
        for _ in range(3):
            allegro_eval.evaluate("error", iodir=d, send=False, timeout=10, legacy_wrap=True)
            self.assertEqual(allegro_eval.evaluate("count", iodir=d, send=False,
                                                   timeout=10)["status"], "ok")
        self.assertEqual(fake.graves, [], "gc() closed the leaked handles")
        allegro_eval.evaluate("hold_claimed", iodir=d, send=False, timeout=10)
        self.assertEqual(len(fake.graves), 1)
        for _ in range(3):
            self.assertEqual(allegro_eval.evaluate("count", iodir=d, send=False,
                                                   timeout=10)["status"], "ok")
        fake.release_holds()
        time.sleep(1.5)
        self.assertEqual(fake.graves, [])
        self.assertEqual([n for n in os.listdir(d) if n.startswith("run-")], [])
        state = bridge_io.read_state(os.path.join(d, "poller.state"), "CCBRIDGE-STATE/1")
        self.assertEqual((state["armed"], state["claim_fails"]), ("yes", 0))


# ============================================================ diagnosis

class Diagnosis(SafeTestCase):

    BANNED = ("which means the file is not loaded", 'skill load("~/pcbenv/ccbridge.il")',
              "not loaded")

    def diag(self, d, **kw):
        text = allegro_eval.diagnose_timeout(d, "9-00000000", False, 5.0, time.time(), "")
        for banned in self.BANNED:
            self.assertNotIn(banned, text)
        return text

    def fresh(self, d, **fields):
        fields.setdefault("session", self.start_epoch + 10)
        write_state_file(d, **fields)

    def test_table(self):
        cases = [
            ("absent+enable", {"enable": True}, None, "No poller heartbeat"),
            ("absent", {}, None, "not armed for this machine"),
            ("old session", {}, {"session": self.start_epoch - 3600},
             "predates this Allegro session"),
            ("stopped", {}, {"armed": "no", "reason": "stopped"}, "stopped by ccbridgeunwatch"),
            ("not armed", {}, {"armed": "no", "reason": "done"}, allegro_eval.NOT_ARMED_TEXT),
            ("busy", {}, {"busy": "yes", "busy_ticks": 20, "last_claim": "1-2"},
             "executing claim 1-2"),
            ("claim fails", {}, {"claim_fails": 3, "last_error": "permission denied"},
             "could not claim req.il 3 times"),
            ("stale pending", {}, {"stale_pending": "yes"}, "stale req.il is locked"),
            ("posted", {}, {"posted_ticks": 5}, "has not run the posted command"),
            ("alive", {}, {}, "the request had not been picked up yet"),
        ]
        for name, setup, state, phrase in cases:
            with self.subTest(name):
                d = self.make_iodir()
                if setup.get("enable"):
                    open(os.path.join(d, "enable"), "w").close()
                if state is not None:
                    self.fresh(d, **state)
                self.assertIn(phrase, self.diag(d))

    def test_stopped_in_this_session_says_v2_is_loaded(self):
        d = self.make_iodir()
        self.fresh(d, armed="no", reason="stopped")
        self.assertIn("ccbridge.il v2 IS loaded", self.diag(d))

    def test_stale_heartbeat(self):
        d = self.make_iodir()
        path = write_state_file(d, session=self.start_epoch + 10)
        old = time.time() - 120
        os.utime(path, (old, old))
        self.assertIn("last poller heartbeat", self.diag(d))

    def test_remote_iodir(self):
        d = self.make_iodir()
        path = write_state_file(d, session=self.start_epoch - 3600)
        old = time.time() - 120
        os.utime(path, (old, old))
        with mock.patch.object(bridge_io, "is_remote", lambda _p: True):
            text = self.diag(d)
        self.assertIn("remote: heartbeat age not comparable", text)
        self.assertNotIn("predates", text, "old-session rule needs a local iodir")
        self.assertNotIn("last poller heartbeat", text)

    def test_old_session_rule_needs_exactly_one_allegro(self):
        d = self.make_iodir()
        self.fresh(d, session=self.start_epoch - 3600)
        self.procs = self.procs * 2
        text = self.diag(d)
        self.assertIn("2 allegro.exe processes are running", text)
        self.assertNotIn("predates", text)

    def test_no_allegro(self):
        d = self.make_iodir()
        self.procs = []
        self.assertIn("allegro.exe is not running.", self.diag(d))

    def test_v1_stop_note_wins_over_an_old_session_state(self):
        d = self.make_iodir()
        self.fresh(d, session=self.start_epoch - 3600)
        bridge_io.save_client_state(d, {"v1_stop": {
            "channel": "rw", "seq": "8-0000beef", "time": time.time() - 10,
            "holders": [[77, "allegro.exe"]], "leftover": "removed"}})
        text = self.diag(d)
        self.assertIn("v1 stopped its poller after seq 8-0000beef", text)
        self.assertIn("IS loaded", text)
        self.assertNotIn("predates", text)

    def test_v1_stop_note_older_than_this_allegro_is_ignored(self):
        d = self.make_iodir()
        open(os.path.join(d, "enable"), "w").close()
        bridge_io.save_client_state(d, {"v1_stop": {
            "channel": "rw", "seq": "8-0000beef", "time": self.start_epoch - 3600,
            "holders": [], "leftover": "removed"}})
        text = self.diag(d)
        self.assertNotIn("8-0000beef", text)
        self.assertIn("No poller heartbeat", text)

    def test_state_parser_tolerates_torn_and_unknown(self):
        d = self.make_iodir()
        path = write_state_file(d, session=123)
        good = slurp(path)
        self.assertEqual(bridge_io.read_state(path, "CCBRIDGE-STATE/1")["session"], "123")
        with open(path, "w", newline="\n") as fh:
            fh.write(good.replace("end: ok\n", ""))
        self.assertIsNone(bridge_io.read_state(path, "CCBRIDGE-STATE/1"))
        with open(path, "w", newline="\n") as fh:
            fh.write(good[: len(good) // 2])
        self.assertIsNone(bridge_io.read_state(path, "CCBRIDGE-STATE/1"))
        with open(path, "w", newline="\n") as fh:
            fh.write(good.replace("end: ok", "future_key: 5\nend: ok"))
        self.assertNotIn("future_key", bridge_io.read_state(path, "CCBRIDGE-STATE/1"))
        self.assertIsNone(bridge_io.read_state(path, "CCBRIDGE-QSTATE/1"), "wrong banner")

    def test_state_values_are_parsed_strictly(self):
        # World-writable input. Bad values are dropped, text is capped.
        d = self.make_iodir()
        path = write_state_file(
            d, session="1; rm -rf", reason="pwned", armed="maybe", claim_fails="-1",
            last_claim="../../x", last_seq="a b", graves="9" * 20,
            last_error="x" * 1000 + "\x07")
        st = bridge_io.read_state(path, "CCBRIDGE-STATE/1")
        for key in ("session", "reason", "armed", "claim_fails", "last_claim", "last_seq",
                    "graves"):
            self.assertNotIn(key, st, key)
        self.assertLessEqual(len(st["last_error"]), 300)
        self.assertTrue(all(" " <= c <= "~" for c in st["last_error"]))

    def test_client_state_json_is_parsed_strictly(self):
        d = self.make_iodir()
        path = os.path.join(d, "client.state.json")
        for bad in ('{"v1_stop": {"channel": "rw", "seq": "1 2", "time": 1, "holders": [],'
                    ' "leftover": "removed"}}', "[1]", "{not json", '{"v1_stop": 5}'):
            with self.subTest(bad[:20]):
                with open(path, "w") as fh:
                    fh.write(bad)
                self.assertEqual(bridge_io.load_client_state(d), {})
        with open(path, "w") as fh:
            fh.write('{"v1_stop": {"channel": "rw", "seq": "1-2", "time": 5, '
                     '"holders": [[1, "a\\u0007b"], ["x", "y"]], "leftover": "held"}}')
        note = bridge_io.load_client_state(d)["v1_stop"]
        self.assertEqual(note["holders"], [[1, "a?b"]])


# ============================================================ Restart Manager

class RestartManager(SafeTestCase):
    SRC = os.path.join(ROOT, "bridge_io.py")

    def src(self):
        with open(self.SRC, encoding="utf-8") as fh:
            return fh.read()

    def test_only_the_four_read_only_calls(self):
        names = set(re.findall(r"\bRm[A-Z]\w+", self.src()))
        self.assertEqual(names, {"RmStartSession", "RmRegisterResources", "RmGetList",
                                 "RmEndSession"})
        for banned in ("RmShutdown", "RmRestart"):
            self.assertNotIn(banned, self.src())

    def test_end_session_in_finally_and_bounded_loop(self):
        src = self.src()
        body = src[src.index("def holders("):src.index("def format_holders(")]
        self.assertRegex(body, r"finally:\s+try:\s+end\(handle\.value\)")
        self.assertIn("tries < _RM_GETLIST_TRIES", body)
        self.assertIn("_RM_GETLIST_TRIES = 3", src)

    def test_dll_is_loaded_from_system32_by_absolute_path(self):
        src = self.src()
        self.assertIn('ctypes.WinDLL(os.path.join(_system32(), "rstrtmgr.dll"))', src)
        self.assertNotIn('WinDLL("rstrtmgr', src)
        self.assertTrue(os.path.isabs(bridge_io._system32()))

    def test_documented_struct_sizes(self):
        import ctypes
        self.assertEqual(ctypes.sizeof(bridge_io._RM_UNIQUE_PROCESS), 12)
        self.assertEqual(ctypes.sizeof(bridge_io._RM_PROCESS_INFO), 668)

    def test_unc_and_errors_give_an_empty_list(self):
        with mock.patch.object(bridge_io, "_rm", lambda: (_ for _ in ()).throw(OSError("x"))):
            self.assertEqual(bridge_io.holders(os.path.join(self.make_iodir(), "a")), [])
        with mock.patch.object(bridge_io, "_rm", side_effect=AssertionError("queried")), \
                mock.patch.object(bridge_io, "guard_path", lambda _p: None):
            self.assertEqual(bridge_io.holders(r"\\server\share\req.il"), [])
        self.assertEqual(bridge_io.format_holders([]), "holder unknown")

    def test_finds_this_process_holding_a_file(self):
        d = self.make_iodir()
        path = os.path.join(d, "held.txt")
        with open(path, "w") as fh:
            fh.write("x")
        with open(path, "rb"):
            found = bridge_io.holders(path)
        self.assertIn(os.getpid(), [pid for pid, _ in found])


# ============================================================ source statics

class SourceStatics(SafeTestCase):

    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
            return fh.read()

    def test_no_stale_rollback_claim(self):
        src = self.read("allegro_eval.py")
        i = src.index("def evaluate(")
        doc = src[i:src.index('"""', src.index('"""', i) + 3)]
        self.assertIn("misdiagnosis", doc)
        self.assertNotIn("database writes are rolled back this way", src)

    def test_no_not_loaded_guess(self):
        src = self.read("allegro_eval.py")
        self.assertNotIn("It did not, which means the file is not", src)
        self.assertNotIn("~/pcbenv/ccbridge.il", src)

    def test_verdict_prefixes(self):
        src = self.read("allegro_eval.py")
        for prefix in ("NOT SENT: ", "NOT RUN: ", "CLAIMED, NO REPLY: ", "UNKNOWN: "):
            self.assertIn('"' + prefix, src)

    def test_cookbook_schema_lists_every_topic(self):
        tool = next(t for t in mcp_server.TOOLS if t["name"] == "allegro_cookbook")
        desc = tool["inputSchema"]["properties"]["topic"]["description"]
        keys = set(re.findall(r"[a-z][a-z-]*", desc.split(":", 1)[1]))
        self.assertEqual(keys, {"basics", *mcp_server.cookbook.RECIPES})
        self.assertIn("symbol", keys)
        self.assertIn("padstack", keys)

    def test_cookbook_header_names_the_release_each_topic_was_measured_on(self):
        cb = mcp_server.cookbook
        for key in ("symbol", "padstack"):
            head = cb.render(key).splitlines()[1]
            self.assertIn("17.2", head)
            self.assertNotIn(cb.RELEASE, head)
        self.assertIn(cb.RELEASE, cb.render("line").splitlines()[1])

    def test_cookbook_field_note_gotchas_carry_a_valid_evidence_tag(self):
        # Field-note gotchas end with （…evidence…, YYYY-MM-DD…）. Topics made of them
        # say 各條標註 in "release" and must list every release their tags mention;
        # older topics get them appended at the end, so nothing untagged may follow.
        import datetime
        cb = mcp_server.cookbook
        releases = r"(?<![\d.])(17\.2|17\.4|22\.1|23\.1|24\.1|25\.1)(?!\d)"
        field_topics = 0
        for key, r in cb.RECIPES.items():
            self.assertRegex(key, r"^[a-z][a-z-]*$")
            self.assertTrue(cb.render(key).startswith("# " + r["title"]), key)
            all_tagged = "各條標註" in r.get("release", "")
            field_topics += all_tagged
            seen_tag, mentioned = False, set()
            for g in r["gotchas"]:
                m = cb.TAGGED.search(g)
                if not m:
                    self.assertFalse(all_tagged or seen_tag, f"{key}: untagged gotcha {g[:40]}")
                    continue
                seen_tag = True
                tag = m.group(0)
                self.assertRegex(tag, r"實測|官方文件|推論|設計分析|審查", key)
                for d in re.findall(r"20\d\d-\d\d-\d\d", tag):
                    datetime.date.fromisoformat(d)
                mentioned.update(re.findall(releases, tag))
            if all_tagged:
                self.assertLessEqual(mentioned, set(re.findall(releases, r["release"])), key)
            elif seen_tag:
                self.assertIn("以自己的標記為準", cb.render(key).splitlines()[2], key)
        self.assertGreaterEqual(field_topics, 19)

    def test_mcp_keeps_the_line_offset_note_and_shows_warnings(self):
        with mock.patch.object(mcp_server, "evaluate", lambda *a, **k: {
                "status": "error", "output": "", "result": "see OUTPUT section",
                "warnings": ["w1"]}):
            text = mcp_server.tool_eval({"code": "x"})
        self.assertIn("--- warnings ---\nw1", text)
        self.assertIn("line N maps to your code line N-2", text)

    def test_mcp_status_lines(self):
        d = self.make_iodir()
        write_state_file(d, session=self.start_epoch + 5, graves=2)
        bridge_io.save_client_state(d, {"v1_stop": {
            "channel": "rw", "seq": "3-0000beef", "time": time.time(), "holders": [],
            "leftover": "held"}})
        with mock.patch.object(allegro_eval, "IO_DIR", d), \
                mock.patch.object(mcp_server, "find_sendcmd", lambda: "fake.exe"), \
                mock.patch.object(mcp_server, "evaluate", lambda *a, **k: {
                    "result": '("pong" "b" "poller armed" "2" 0)', "warnings": []}):
            text = mcp_server.tool_status({})
        self.assertIn("allegro.exe: 1 running (pid 4242", text)
        self.assertIn("poller.state (unverified): v2 session", text)
        self.assertIn("graves 2", text)
        self.assertIn("v1 stop note: ccbridge.il v1 stopped its poller after seq 3-0000beef",
                      text)


# ============================================================ ccbridge.il statics

class SkillSource:
    """Helpers that read skill/ccbridge.il; mixed into the SKILL test classes."""

    def raw(self) -> str:
        with open(SKILL, encoding="ascii") as fh:
            return fh.read()

    def code(self) -> str:
        return req_check._blank_strings_and_comments(self.raw())[0]

    def comments_only_blanked(self) -> str:
        """Comments blanked, string literals kept (same offsets as raw)."""
        raw = self.raw()
        blank = self.code()
        out = []
        in_str = False
        i = 0
        while i < len(raw):
            c = raw[i]
            if in_str:
                out.append(c)
                if c == "\\":
                    out.append(raw[i + 1])
                    i += 2
                    continue
                if c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
                out.append(c)
            else:
                out.append(c if blank[i] == c else " ")
            i += 1
        return "".join(out)

    def defun(self, name: str, code: str | None = None) -> str:
        code = self.code() if code is None else code
        m = re.search(r"defun\(\s*" + name + r"\s*\(", code)
        self.assertIsNotNone(m, name)
        depth = 0
        start = code.index("(", m.start())
        for i in range(start, len(code)):
            if code[i] == "(":
                depth += 1
            elif code[i] == ")":
                depth -= 1
                if depth == 0:
                    return code[m.start():i + 1]
        self.fail(f"unbalanced defun {name}")

    def defun_raw(self, name: str) -> str:
        """The defun with comments blanked but string literals kept."""
        return self.defun(name, self.comments_only_blanked())

    @staticmethod
    def span(code: str, start: int) -> tuple[int, int]:
        """(open, close) offsets of the parenthesised form whose '(' is the
        first one at or after start."""
        i = code.index("(", start)
        depth = 0
        for j in range(i, len(code)):
            if code[j] == "(":
                depth += 1
            elif code[j] == ")":
                depth -= 1
                if depth == 0:
                    return i, j
        raise AssertionError("unbalanced form")

    def defun_names(self) -> list[str]:
        return re.findall(r"defun\(\s*(\w+)\s*\(", self.code())

    def top_forms(self) -> list[str]:
        """Every top-level form of the blanked code, in order."""
        code = self.code()
        forms, depth, start = [], 0, None
        for i, c in enumerate(code):
            if start is None and depth == 0 and not c.isspace():
                start = i
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            if start is not None and depth == 0 and c in ")\n":
                forms.append(code[start:i + 1].strip())
                start = None
        if start is not None:
            forms.append(code[start:].strip())
        return [f for f in forms if f]


class SkillStatic(SkillSource, SafeTestCase):

    def test_pure_ascii_no_bom(self):
        with open(SKILL, "rb") as fh:
            raw = fh.read()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(all(b < 128 for b in raw))

    def test_passes_the_repo_gate(self):
        self.assertEqual(req_check.check_file(SKILL, protocol=False), [])

    def test_version_two(self):
        self.assertRegex(self.code(), r'(?m)^ccBridgeVersion = ')
        self.assertIn('ccBridgeVersion = "2"', self.raw())

    def test_unwatch_only_by_the_command(self):
        code = self.code()
        self.assertEqual(len(re.findall(r"ccBridgeUnwatch\s*\(", code)), 1,
                         "ccBridgeUnwatch( may appear only in its own defun")
        self.assertRegex(code, r"defun\(\s*ccBridgeUnwatch\s*\(")
        refs = [m.start() for m in re.finditer(r"ccBridgeUnwatch", code)]
        for pos in refs:
            line = code[code.rfind("\n", 0, pos) + 1:code.find("\n", pos)]
            self.assertTrue(line.lstrip().startswith(("defun(", "axlCmdRegister(")), line)

    def test_claim_before_load_and_respond_before_bury(self):
        run = self.defun("ccBridgeRun")
        self.assertLess(run.index("ccBridgeClaim("), run.index("load("))
        self.assertLess(run.index("ccBridgeRespond"), run.index("ccBridgeBury("))

    def test_r1_claim_failure_neither_runs_nor_answers(self):
        # Every early exit before the claim succeeded returns nil and
        # writes no response; the Exec fallback answers only a claimed request;
        # a nil capture port still runs the request with capture: no.
        run = self.defun("ccBridgeRun")
        claim_at = run.index("unless( ccBridgeClaim(")
        _, claim_end = self.span(run, claim_at)
        before = run[:claim_end + 1]
        self.assertNotIn("ccBridgeRespond", before, "a response before the claim succeeded")
        self.assertNotIn("load(", before)
        for m in re.finditer(r"unless\(\s*ccb2_tok\b|unless\(\s*ccBridgeClaim\(", run):
            a, b = self.span(run, m.start())
            branch = run[a:b + 1]
            self.assertIn("return(nil)", branch)
            self.assertNotIn("ccBridgeRespond", branch)
        exec_ = self.defun("ccBridgeExec")
        fallback = exec_.index("ccBridgeRespond2(")
        guard = exec_.index("when( ccBridgeCurRun")
        a, b = self.span(exec_, guard)
        self.assertTrue(a < fallback < b, "the fallback answer must sit inside when( ccBridgeCurRun")
        self.assertEqual(exec_.count("ccBridgeRespond"), 1)
        out_at = run.index("outfile(")
        load_at = run.index("load(")
        self.assertNotIn("return(", run[out_at:load_at],
                         "a nil capture port must not stop the request")
        self.assertIn('ccb2_cap = if( ccb2_p "yes" "no")', self.defun_raw("ccBridgeRun"))

    def test_answer_uses_the_frame_local_seq_and_token(self):
        # The seq handed to ccBridgeRespond2 is the frame-local
        # variable assigned from ccBridgeReadSeq, and after load() it is only
        # ever replaced when ReadSeq found no seq line.
        run = self.defun("ccBridgeRun")
        m = re.search(r"\b(ccb2_\w+)\s*=\s*ccBridgeReadSeq\(\s*(ccb2_\w+)\s*\)", run)
        self.assertIsNotNone(m, "ReadSeq result must land in a ccb2_ local")
        seq_var, run_var = m.group(1), m.group(2)
        load_at = run.index("load(")
        self.assertLess(m.start(), load_at)
        args = re.search(r"ccBridgeRespond2\(\s*([^()]*?)\)", run).group(1).split()
        self.assertEqual(args[0], seq_var, "Respond2 must answer with the ReadSeq local")
        self.assertEqual(len(args), 6)
        self.assertTrue(all(a.startswith("ccb2_") for a in args), args)
        for a in re.finditer(r"\b" + seq_var + r"\s*=(?!=)", run[load_at:]):
            pos = load_at + a.start()
            line = run[run.rfind("\n", 0, pos) + 1:run.find("\n", pos)]
            self.assertRegex(line.strip(), r"^unless\(\s*" + seq_var + r"\s+" + seq_var + r"\s*=",
                             "after load() the seq may change only when no seq line was read")
        self.assertIn(f"load({run_var})", run)
        self.assertLess(run.index("ccBridgeWriteState("), load_at,
                        "state written right after the claim")
        read = self.defun_raw("ccBridgeReadSeq")
        self.assertIn('equal(substring(ccb2_line 1 15) "ccBridgeSeq = \\"")', read)
        self.assertIn('parseString(ccb2_line "\\"")', read)
        self.assertIn("return(ccBridgeSafeSeq(cadr(ccb2_parts)))", read)
        for r in re.finditer(r"return\(nil\)", read):
            line = read[read.rfind("\n", 0, r.start()) + 1:r.start()]
            self.assertIn("unless(", line, "ReadSeq may return nil only from a guard")

    def test_claim_is_errset_rename_with_exclusivity_guard(self):
        claim = self.defun("ccBridgeClaim")
        self.assertIn("errset(renameFile(ccb2_req ccb2_run))", claim)
        self.assertIn("ccBridgeErrText()", claim)
        self.assertIn("errset(deleteFile(ccb2_run))", claim)

    def test_bury_collects_garbage_once_then_graves(self):
        bury = self.defun("ccBridgeBury")
        self.assertEqual(bury.count("gc()"), 1)
        self.assertLess(bury.index("gc()"), bury.index("ccBridgeGraves = cons("))
        self.assertIn("lessp(length(ccBridgeGraves) 200)", bury)
        self.assertIn("zerop(mod(ccBridgeTick 15))", self.defun("ccBridgePollBody"))

    def test_no_readwrite_busy_auto_clear(self):
        code = self.code()
        for name in ("ccBridgePollBody", "ccBridgePoll2", "ccBridgePoll", "ccBridgeIsStale",
                     "ccBridgeSweepGraves"):
            body = self.defun(name)
            self.assertNotRegex(body, r"ccBridgeBusy\s*=\s*nil", name)
            self.assertNotIn("ccBridgeRestorePorts", body, name)
        clears = [m.start() for m in re.finditer(r"ccBridgeBusy\s*=\s*nil", code)]
        allowed = [self.defun("ccBridgeExec"), self.defun("ccBridgeReset")]
        for pos in clears:
            line = code[code.rfind("\n", 0, pos) + 1:code.find("\n", pos)]
            if "boundp" in line:
                continue
            self.assertTrue(any(line.strip() in body for body in allowed), line)
        self.assertNotIn("busy-cleared", self.raw())

    def test_constant_format_strings(self):
        src = self.comments_only_blanked()
        code = self.code()
        rules = {"axlMsgPut": 0, "printf": 0, "error": 0, "warn": 0,
                 "fprintf": 1, "sprintf": 1}
        found = 0
        for fn, skip in rules.items():
            for m in re.finditer(r"(?<![A-Za-z0-9_])" + fn + r"\(", code):
                found += 1
                i = m.end()
                args = src[i:i + 200].lstrip()
                if skip:
                    first = re.match(r"[A-Za-z0-9_]+", args)
                    self.assertIsNotNone(first, src[m.start():m.start() + 60])
                    args = args[first.end():].lstrip()
                self.assertTrue(args.startswith('"'),
                                f"{fn} needs a constant format: {src[m.start():m.start() + 70]!r}")
        self.assertGreater(found, 40)

    ASSIGN = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_]\w*)\s*=(?![=])|setq\(\s*([A-Za-z_]\w*)")

    def test_boundp_guards(self):
        # At top level only ccBridgeDir and ccBridgeVersion are
        # assigned outright, by = or setq. Any other top-level form that
        # assigns is an unless( boundp('X) ...) guard for X itself, or the
        # enable-gated load block, which may set only ccBridgeMayAcquire.
        top = []
        for form in self.top_forms():
            if form.startswith("defun("):
                continue
            names = [a or b for a, b in self.ASSIGN.findall(form)]
            if not names:
                continue
            g = re.match(r"unless\(\s*boundp\('(\w+)\)", form)
            if g:
                self.assertEqual(set(names) - {g.group(1), "ccb2_t"}, set(),
                                 f"a boundp guard for {g.group(1)} assigns others: {form[:80]}")
                continue
            if form.startswith("when( and( ccBridgeDir isFile(ccBridgePath("):
                self.assertEqual(set(names), {"ccBridgeMayAcquire"}, form[:80])
                continue
            top.extend(names)
        self.assertEqual(sorted(top), ["ccBridgeDir", "ccBridgeVersion"])
        code = self.code()
        assigned = set(re.findall(r"\b(ccBridge\w+)\s*=[^=]", code)) - {"ccBridgeDir",
                                                                        "ccBridgeVersion"}
        self.assertGreater(len(assigned), 15)
        for name in sorted(assigned):
            self.assertRegex(code, r"unless\(\s*boundp\('" + name + r"\)\s*" + name + r"\s*=",
                             f"{name} is not boundp-guarded")

    def test_poll2_checks_its_timer(self):
        poll2 = self.defun("ccBridgePoll2")
        self.assertIn("unless( eq(timerId ccBridgeTimerId)", poll2)
        self.assertLess(poll2.index("axlUIWTimerRemove(timerId)"),
                        poll2.index("ccBridgePollBody()"))
        self.assertIn("axlUIWTimerAdd(nil 700 nil 'ccBridgePoll2)", self.defun("ccBridgeWatch"))

    def test_respond_keeps_the_v1_signature(self):
        self.assertRegex(self.code(), r"defun\(\s*ccBridgeRespond\s*\(seq status outPath result\)")

    TIMER_PATH = ("ccBridgePollBody", "ccBridgePoll2", "ccBridgeIsStale",
                  "ccBridgeSweepGraves", "ccBridgeWriteState", "ccBridgeStateLines",
                  "ccBridgeGravePath", "ccBridgeTokenp", "ccBridgeBaseInDir", "ccBridgeShow",
                  "ccBridgeOwns", "ccBridgeStopTimer", "ccBridgeStateTime", "ccBridgeRetryTick",
                  "ccBridgeRetryBody", "ccBridgeRetryStop")

    def test_seq_validation_stays_out_of_the_timer_path(self):
        self.assertIn('rexMatchp(', self.defun("ccBridgeSafeSeq"))
        for name in self.TIMER_PATH:
            body = self.defun(name)
            self.assertNotIn("rexMatchp", body, name)
            self.assertNotIn("ccBridgeSafeSeq", body, name)
            self.assertNotIn("ccBridgeClaimedPath", body, name)
            self.assertNotIn("pcreMatchp", body, name)

    def test_s17_seq_validation_is_in_ccbridge_il(self):
        # The exact rule lives in the shipped SKILL, not only in the
        # fake, and both lines that echo the seq go through it.
        safe = self.defun_raw("ccBridgeSafeSeq")
        self.assertIn('rexMatchp("^[-0-9A-Za-z]*$" ccb2_seq)', safe)
        self.assertIn("greaterp(strlen(ccb2_seq) 0)", safe)
        self.assertIn("lessp(strlen(ccb2_seq) 41)", safe)
        self.assertIn('unless( stringp(ccb2_seq) return("invalid"))', safe)
        resp = self.defun_raw("ccBridgeRespond2")
        self.assertLess(resp.index("ccb2_safe = ccBridgeSafeSeq(ccb2_seq)"), resp.index("fprintf("))
        self.assertIn('fprintf(ccb2_p "seq: %s\\n" ccb2_safe)', resp)
        self.assertIn('fprintf(ccb2_done "%s\\n" ccb2_safe)', resp)
        self.assertEqual(len(re.findall(r"\bccb2_seq\b", self.defun("ccBridgeRespond2"))), 2,
                         "the raw seq is used only to compute ccb2_safe")

    LOAD_GATE = 'when( and( ccBridgeDir isFile(ccBridgePath("enable")))'

    def test_load_time_work_is_inside_the_enable_gate(self):
        src = self.comments_only_blanked()
        tail = src[src.rindex("axlCmdRegister("):]
        g0, g1 = self.span(tail, tail.index(self.LOAD_GATE))
        for call in ("ccBridgeOwn()", "ccBridgeTakeover()", "ccBridgeWatch()",
                     "ccBridgeRefused()", "ccBridgeRetryStart()"):
            self.assertEqual(tail.count(call), 1, call)
            self.assertTrue(g0 < tail.index(call) < g1, call)
        # Sweep, discard and arm belong to the owner; the other branch only waits.
        owner = tail.index("if( ccBridgeOwn() then")
        self.assertLess(owner, tail.index("ccBridgeTakeover()"))
        self.assertLess(tail.index("ccBridgeTakeover()"), tail.index("ccBridgeWatch()"))
        refused = tail.rindex("else")
        self.assertLess(tail.index("ccBridgeWatch()"), refused)
        self.assertLess(refused, tail.index("ccBridgeRefused()"))
        self.assertLess(tail.index("ccBridgeRefused()"), tail.index("ccBridgeRetryStart()"))
        for call in ("deleteFile(", "ccBridgeWriteState(", "ccBridgeStartupSweep(", "defun("):
            self.assertNotIn(call, tail, "done through the calls above only")
        self.assertIn("'ccBridgeStaleAny", self.defun("ccBridgeTakeover"),
                      "sentinel when mtime is unreadable")

    def test_r6_arms_regardless_and_exec_keeps_the_stale_gate(self):
        # An owner arms whatever became of the stale req.il: the result of
        # ccBridgeTakeover is not looked at, and neither the load block nor
        # ccBridgeWatch reads the stale state. Exec and the poll tick both stop
        # at IsStale first.
        src = self.comments_only_blanked()
        tail = src[src.rindex("axlCmdRegister("):]
        g0, g1 = self.span(tail, tail.index(self.LOAD_GATE))
        watch = tail.index("ccBridgeWatch()")
        self.assertTrue(g0 < watch < g1, "arming must stay inside the enable gate")
        self.assertRegex(tail, r"(?m)^ +ccBridgeTakeover\(\)$")
        self.assertRegex(self.defun("ccBridgeWatch"), r"(?m)^ +ccBridgeTakeover\(\)$")
        for body in (tail, self.defun("ccBridgeWatch")):
            self.assertNotIn("ccBridgeStaleTime", body)
            self.assertNotIn("ccBridgeIsStale", body)
        exec_ = self.defun("ccBridgeExec")
        self.assertIn("when( ccBridgeIsStale() return(nil))", exec_)
        self.assertLess(exec_.index("ccBridgeIsStale()"), exec_.index("ccBridgeRun()"))
        self.assertLess(exec_.index("ccBridgeIsStale()"), exec_.index("ccBridgeBusy = t"))
        poll = self.defun("ccBridgePollBody")
        self.assertIn("when( ccBridgeIsStale() return(t))", poll)
        self.assertLess(poll.index("ccBridgeIsStale()"), poll.index("axlShellPost("))

    def test_header_keeps_three_translated_starred_entries_and_new_log(self):
        raw = self.raw()
        header = raw[:raw.index("ccBridgeDir = ")]
        self.assertIn("2026-09-19", header)
        self.assertGreaterEqual(header.count("[*]"), 9)
        self.assertNotIn("Allegro has NO ipc*", header)
        self.assertIn("The marker is not redundant", header)
        self.assertIn("stale by definition", header)
        self.assertIn("errset alone would be worse than before", header)


# ============================================================ real 17.4 output

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "real17_4")
# The probe ran in a per-session temp directory; the fixtures carry this
# placeholder in its place.
P1_IO = "<TEMP>/bridge/p1/io"


def fixture_bytes(name: str) -> bytes:
    with open(os.path.join(FIXTURES, name), "rb") as fh:
        return fh.read()


class RealSkillOutput(FakeCase):
    """Files written by the real ccbridge.il v2 on 17.4 (headless probe,
    2026-09-19), kept byte for byte except that the probe's IO directory is
    replaced by P1_IO. SKILL's outfile writes CR LF."""

    # name: (seq, status, output, result, claim) after map_sentinel
    EXPECTED = {
        "resp_r1_ok.txt": ("1-aaaaaaaa", "ok", "", '("pong" 1 2)', "1789755321-1"),
        "resp_r2_err.txt": ("2-bbbbbbbb", "error",
                            "*Error* eval: undefined function - p1Undefined\n",
                            "see OUTPUT section", "1789755321-2"),
        "resp_r3_legacy_err.txt": (
            "3-cccccccc", "error",
            "*Error* eval: undefined function - p1Undefined\n"
            '*Error* load: error while loading file - "' + P1_IO
            + '/run-1789755321-3.il" at line 4\n',
            "see OUTPUT section", "1789755321-3"),
        "resp_r4_output.txt": ("4-dddddddd", "ok", "line one\nline two\n", '("done")',
                               "1789755321-4"),
        "resp_r6_badseq.txt": ("invalid", "ok", "", '("x")', "1789755321-6"),
    }

    def test_fixtures_are_the_crlf_bytes_skill_wrote(self):
        for name in list(self.EXPECTED) + ["done_r1_ok.txt", "state_r6_badseq.txt"]:
            with self.subTest(name):
                raw = fixture_bytes(name)
                self.assertIn(b"\r\n", raw)
                self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), "every line ends CR LF")

    def test_each_real_response_parses(self):
        for name, (seq, status, output, result, claim) in self.EXPECTED.items():
            with self.subTest(name):
                parsed = allegro_eval.map_sentinel(
                    allegro_eval.parse_response(fixture_bytes(name).decode("utf-8")))
                self.assertEqual(
                    (parsed["seq"], parsed["status"], parsed["output"], parsed["result"]),
                    (seq, status, output, result))
                self.assertEqual((parsed["bridge"], parsed["claim"], parsed["capture"],
                                  parsed["complete"]), ("2", claim, "yes", True))

    def test_r2_runtime_error_is_error_not_ok(self):
        parsed = allegro_eval.map_sentinel(
            allegro_eval.parse_response(fixture_bytes("resp_r2_err.txt").decode("utf-8")))
        self.assertEqual(parsed["status"], "error")
        self.assertIn("*Error* eval: undefined function - p1Undefined", parsed["output"])
        self.assertEqual(parsed["output"].rstrip("\n"),
                         "*Error* eval: undefined function - p1Undefined")

    def test_r4_output_lines(self):
        parsed = allegro_eval.parse_response(fixture_bytes("resp_r4_output.txt").decode("utf-8"))
        self.assertEqual(parsed["output"].rstrip("\n"), "line one\nline two")

    def test_take_response_accepts_the_real_pair(self):
        d = self.make_iodir()
        with open(os.path.join(d, "resp.txt"), "wb") as fh:
            fh.write(fixture_bytes("resp_r1_ok.txt"))
        with open(os.path.join(d, "resp.done"), "wb") as fh:
            fh.write(fixture_bytes("done_r1_ok.txt"))
        parsed = allegro_eval._take_response(d, "1-aaaaaaaa", {})
        self.assertIsNotNone(parsed, "the real resp.done / resp.txt pair was not accepted")
        self.assertEqual((parsed["status"], parsed["output"], parsed["result"]),
                         ("ok", "", '("pong" 1 2)'))
        with open(os.path.join(d, "resp.txt"), "wb") as fh:
            fh.write(fixture_bytes("resp_r2_err.txt"))
        with open(os.path.join(d, "resp.done"), "wb") as fh:
            fh.write(b"2-bbbbbbbb\r\n")
        res = allegro_eval._finish(d, "2-bbbbbbbb", "0" * 64,
                                   allegro_eval._take_response(d, "2-bbbbbbbb", {}), "", [])
        self.assertEqual((res["status"], res["result"]), ("error", "see OUTPUT section"))

    def test_real_poller_state_parses(self):
        d = self.make_iodir()
        path = os.path.join(d, "poller.state")
        with open(path, "wb") as fh:
            fh.write(fixture_bytes("state_r6_badseq.txt"))
        st = bridge_io.read_state(path, "CCBRIDGE-STATE/1")
        self.assertIsNotNone(st)
        # These are the pre-fix SKILL's values (it reported busy: yes after done).
        self.assertEqual(
            {k: st[k] for k in ("bridge", "session", "reason", "armed", "tick", "busy",
                                "claim_fails", "graves", "stale_pending", "last_claim",
                                "last_seq")},
            {"bridge": "2", "session": "1789755321", "reason": "done", "armed": "no",
             "tick": 0, "busy": "yes", "claim_fails": 0, "graves": 0, "stale_pending": "no",
             "last_claim": "1789755321-6", "last_seq": "invalid"})
        self.assertTrue(st["last_error"].startswith('("deleteFile" 1 t nil'), st["last_error"])
        self.assertNotIn("\r", st["last_error"])

    def test_claim_scan_reads_a_crlf_run_file(self):
        d = self.make_iodir()
        seq = "12-0badcafe"
        with open(os.path.join(d, "run-1789755321-9.il"), "wb") as fh:
            fh.write(allegro_eval.wrap("t", seq).replace("\n", "\r\n").encode("ascii"))
        v = allegro_eval._claim_scan(d, seq, "req.il disappeared")
        self.assertEqual(v.kind, "CLAIMED, NO REPLY")

    def test_fake_writes_crlf_like_skill_in_both_modes(self):
        for mode in ("v1", "v2"):
            with self.subTest(mode):
                d = self.make_iodir()
                fake = self.start_fake(d, mode)
                bridge_io.atomic_write(d, "req.il", allegro_eval.wrap("print:hi", "5-00000000"),
                                       "req-x.tmp")
                deadline = time.time() + 5
                while not fake.responses and time.time() < deadline:
                    time.sleep(0.05)
                with open(os.path.join(d, "resp.txt"), "rb") as fh:
                    resp = fh.read()
                with open(os.path.join(d, "resp.done"), "rb") as fh:
                    done = fh.read()
                self.assertEqual(done, b"5-00000000\r\n")
                self.assertEqual(resp.count(b"\n"), resp.count(b"\r\n"))
                self.assertIn(b"---END---\r\n", resp)
                if mode == "v2":
                    with open(os.path.join(d, "poller.state"), "rb") as fh:
                        self.assertIn(b"end: ok\r\n", fh.read())


# ============================================================ SKILL scope and guard

class SkillScopeAndGuard(SkillSource, SafeTestCase):

    # Run while request code is on the stack, or after it.
    LISTED = ("ccBridgeRun", "ccBridgeExec", "ccBridgeClaim", "ccBridgeBury",
              "ccBridgeReadSeq", "ccBridgeRespond2", "ccBridgeCopyInto")
    # Signatures fixed by other callers: v1 callers and axlUIWTimerAdd.
    FIXED_PARAMS = ("ccBridgeRespond", "ccBridgePoll", "ccBridgePoll2")

    def locals_of(self, name: str) -> tuple[list[str], list[str]]:
        body = self.defun(name)
        params = re.match(r"defun\(\s*\w+\s*\(([^()]*)\)", body).group(1).split()
        names = []
        for m in re.finditer(r"\b(?:prog|let)\(\s*\(([^()]*)\)", body):
            names.extend(m.group(1).split())
        names.extend(re.findall(r"\bforeach\(\s*(\w+)", body))
        return params, names

    def test_every_local_is_reserved(self):
        names = self.defun_names()
        self.assertGreater(len(names), 30)
        for name in self.LISTED:
            self.assertIn(name, names)
        for name in names:
            params, locals_ = self.locals_of(name)
            with self.subTest(name):
                for v in locals_:
                    self.assertTrue(v.startswith("ccb2_"), f"{name}: local {v}")
                if name not in self.FIXED_PARAMS:
                    for v in params:
                        self.assertTrue(v.startswith("ccb2_"), f"{name}: parameter {v}")
        for name in self.LISTED:
            params, locals_ = self.locals_of(name)
            self.assertTrue(params or locals_ or name in ("ccBridgeRun", "ccBridgeExec"))
        self.assertTrue(self.locals_of("ccBridgeRun")[1], "ccBridgeRun has locals to protect")
        # No _-prefixed identifier anywhere in the code, locals or otherwise.
        self.assertEqual(re.findall(r"(?<![A-Za-z0-9_])_[A-Za-z]\w*", self.code()), [])

    def test_bury_refuses_before_any_delete(self):
        bury = self.defun("ccBridgeBury")
        guard = bury.index("unless( ccBridgeClaimedPath(ccb2_path nil)")
        a, b = self.span(bury, guard)
        branch = bury[a:b + 1]
        self.assertIn("return(nil)", branch)
        self.assertIn("axlMsgPut(", branch)
        self.assertEqual(branch.count("axlMsgPut("), 1)
        self.assertNotIn("deleteFile(", branch)
        self.assertLess(guard, bury.index("deleteFile("))
        self.assertLess(guard, bury.index("isFile("))
        raw = self.defun_raw("ccBridgeBury")
        self.assertIn('axlMsgPut("ccbridge: refused to delete %s: not a claimed file in the '
                      'bridge directory" ccBridgeShow(ccb2_path))', raw)

    def test_copy_into_reads_only_a_claimed_out_file(self):
        copy = self.defun("ccBridgeCopyInto")
        guard = copy.index("unless( ccBridgeClaimedPath(ccb2_path t)")
        a, b = self.span(copy, guard)
        self.assertIn("return(t)", copy[a:b + 1])
        self.assertIn("axlMsgPut(", copy[a:b + 1])
        self.assertLess(b, copy.index("infile("))

    def test_grave_sweep_checks_every_path_without_regex(self):
        sweep = self.defun("ccBridgeSweepGraves")
        self.assertLess(sweep.index("ccBridgeGravePath(ccb2_g)"), sweep.index("deleteFile("))
        a, b = self.span(sweep, sweep.index("if( ccBridgeGravePath("))
        self.assertIn("deleteFile(", sweep[a:b + 1])
        self.assertIn("axlMsgPut(", sweep[sweep.index("else", a):b + 1])
        grave = self.defun_raw("ccBridgeGravePath")
        self.assertIn('when( equal(ccb2_path ccBridgePath("out.tmp")) return(t))', grave)
        self.assertIn("ccb2_base = ccBridgeBaseInDir(ccb2_path)", grave)
        self.assertIn('equal(substring(ccb2_base 1 4) "run-")', grave)
        self.assertIn("return(ccBridgeTokenp(ccb2_mid))", grave)

    def test_startup_sweep_deletes_only_through_bury(self):
        sweep = self.defun("ccBridgeStartupSweep")
        self.assertNotIn("deleteFile(", sweep)
        self.assertEqual(sweep.count("ccBridgeBury("), 2)

    def test_claimed_path_rule(self):
        rule = self.defun_raw("ccBridgeClaimedPath")
        il = 'rexMatchp("^run-[0-9][0-9]*-[0-9][0-9]*[.]il$" ccb2_base)'
        out = 'rexMatchp("^run-[0-9][0-9]*-[0-9][0-9]*[.]out$" ccb2_base)'
        self.assertIn(out, rule)
        self.assertIn(il, rule)
        self.assertLess(rule.index(out), rule.index("when( ccb2_outOnly return(nil))"))
        self.assertLess(rule.index("when( ccb2_outOnly return(nil))"), rule.index(il))
        self.assertIn('return(equal(ccb2_path ccBridgePath("out.tmp")))', rule)
        self.assertIn("unless( ccb2_base return(nil))", rule)
        base = self.defun_raw("ccBridgeBaseInDir")
        self.assertIn('rindex(ccb2_path "/")', base)
        self.assertIn("equal(substring(ccb2_path 1 ccb2_dirLen) ccBridgeDir)", base)

    def test_delete_sites(self):
        # deleteFile runs only in: the claim's exclusivity guard (its own
        # fresh run path), Bury and the grave sweep (both guarded), the stale
        # req.il handling and the takeover by a new owner (req.il only), and
        # the ownership functions (owner.lock and their own tmp file only).
        code = self.code()
        allowed = {
            "ccBridgeClaim": {"ccb2_run"}, "ccBridgeBury": {"ccb2_path"},
            "ccBridgeSweepGraves": {"ccb2_g"}, "ccBridgeIsStale": {"ccb2_req"},
            "ccBridgeTakeover": {"ccb2_req"}, "ccBridgeOwnAs": {"ccb2_lock"},
            "ccBridgeRetryBody": {"ccb2_lock"},
            "ccBridgeOwn": {'ccBridgePath(strcat("owner-" ccb2_tok ".tmp"))'},
            "ccBridgeRelease": {'ccBridgePath("owner.lock")'},
        }
        src = self.comments_only_blanked()
        spans = {n: self.span(code, re.search(r"defun\(\s*" + n + r"\s*\(", code).start())
                 for n in self.defun_names()}
        for m in re.finditer(r"deleteFile\(", code):
            owner = [n for n, (a, b) in spans.items() if a < m.start() < b]
            self.assertTrue(owner, "no delete at top level")
            self.assertIn(owner[0], allowed, owner)
            a, b = self.span(code, m.start())
            self.assertIn(src[a + 1:b], allowed[owner[0]], owner[0])
        for name in ("ccBridgeIsStale", "ccBridgeTakeover"):
            self.assertIn('ccb2_req = ccBridgePath("req.il")', self.defun_raw(name))
            self.assertIn("deleteFile(ccb2_req)", self.defun(name))
        for name in ("ccBridgeOwnAs", "ccBridgeRetryBody"):
            self.assertIn('ccb2_lock = ccBridgePath("owner.lock")', self.defun_raw(name))


# ============================================================ busy and last_error

class BusyAndLastError(SkillSource, FakeCase):

    def test_terminal_states_are_written_after_busy_is_cleared(self):
        exec_ = self.defun("ccBridgeExec")
        clear = exec_.index("ccBridgeBusy = nil")
        write = exec_.index("ccBridgeWriteState(ccb2_reason)")
        self.assertLess(clear, write)
        self.assertEqual(exec_.count("ccBridgeWriteState("), 1)
        raw = self.defun_raw("ccBridgeExec")
        self.assertIn('ccb2_reason = "done"', raw)
        self.assertIn('ccb2_reason = "internal-error"', raw)
        self.assertNotIn("ccBridgeWriteState(", self.defun("ccBridgeRun")[
            self.defun("ccBridgeRun").index("load("):])
        lines = self.defun_raw("ccBridgeStateLines")
        self.assertIn("ccb2_busy = and( ccBridgeBusy not( member(ccb2_reason "
                      "'(\"done\" \"claim-failed\" \"internal-error\"))))", lines)
        self.assertIn('fprintf(ccb2_p "busy: %s\\n" if( ccb2_busy "yes" "no"))', lines)

    def test_a_successful_claim_clears_the_last_error(self):
        run = self.defun("ccBridgeRun")
        a, b = self.span(run, run.index("unless( ccBridgeClaim("))
        clear = run.index("ccBridgeLastErr =   \n")
        self.assertTrue(b < clear < run.index("load("))
        self.assertIn('ccBridgeLastErr = ""', self.defun_raw("ccBridgeRun"))

    def test_fake_claim_failed_then_done_say_not_busy_and_clear_the_error(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        state_path = os.path.join(d, "poller.state")

        def state():
            return bridge_io.read_state(state_path, "CCBRIDGE-STATE/1") or {}
        req = os.path.join(d, "req.il")
        with open(req, "w", newline="\n") as fh:            # held: rename fails
            fh.write(allegro_eval.wrap("count", "6-00000000"))
            fh.flush()
            deadline = time.time() + 5
            while state().get("reason") != "claim-failed" and time.time() < deadline:
                time.sleep(0.05)
            st = state()
            self.assertEqual((st.get("reason"), st.get("busy")), ("claim-failed", "no"))
            self.assertTrue(st.get("last_error"))
        deadline = time.time() + 5
        while state().get("reason") != "done" and time.time() < deadline:
            time.sleep(0.05)
        st = state()
        self.assertEqual((st.get("reason"), st.get("busy"), st.get("last_error"),
                          st.get("last_seq")), ("done", "no", "", "6-00000000"))
        self.assertEqual(fake.responses, ["6-00000000"])


# ============================================================ client.state.json

class MalformedClientState(FakeCase):

    BAD_TIMES = ("1e400", '"1789000000"', "-5", "1" + "0" * 400, "NaN", "Infinity",
                 str(int(time.time()) + 3 * 86400))

    def put(self, d, when: str) -> None:
        with open(os.path.join(d, "client.state.json"), "w") as fh:
            fh.write('{"v1_stop": {"channel": "rw", "seq": "8-0000beef", "time": %s, '
                     '"holders": [], "leftover": "removed"}}' % when)

    def test_bad_time_is_ignored_with_one_warning(self):
        for when in self.BAD_TIMES:
            with self.subTest(when[:12]):
                d = self.make_iodir()
                self.put(d, when)
                st = bridge_io.load_client_state(d)
                self.assertNotIn("v1_stop", st)
                self.assertTrue(st["warning"].startswith("ignored malformed client.state.json"))
                self.assertEqual(st["warning"].count("\n"), 0)
                self.assertEqual(allegro_eval.v1_stop_line(d), "v1 stop note: " + st["warning"])
                text = allegro_eval.diagnose_timeout(d, "9-00000000", False, 5.0, time.time(), "")
                self.assertIn("ignored malformed client.state.json", text)
                self.assertNotIn("8-0000beef", text)

    def test_good_times_still_count(self):
        for when in ("1789000000", "1789000000.5", str(int(time.time()) + 3600)):
            with self.subTest(when):
                d = self.make_iodir()
                self.put(d, when)
                st = bridge_io.load_client_state(d)
                self.assertEqual(st["v1_stop"]["seq"], "8-0000beef")
                self.assertNotIn("warning", st)

    def test_timeout_verdict_survives_a_bad_note(self):
        d = self.make_iodir()
        self.short_linger()
        self.put(d, "1e400")
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("count", iodir=d, send=False, timeout=0.2)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT RUN:"), msg)
        self.assertIn("ignored malformed client.state.json", msg)

    def test_status_and_a_successful_request_survive_a_bad_note(self):
        d = self.make_iodir()
        self.put(d, "1" + "0" * 400)
        with mock.patch.object(allegro_eval, "IO_DIR", d), \
                mock.patch.object(mcp_server, "find_sendcmd", lambda: "fake.exe"), \
                mock.patch.object(mcp_server, "evaluate", lambda *a, **k: {
                    "result": '("pong" "b" "poller armed" "2" 0)', "warnings": []}):
            text = mcp_server.tool_status({})
        self.assertIn("v1 stop note: ignored malformed client.state.json", text)
        self.start_fake(d, "v2")
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(bridge_io.load_client_state(d), {}, "the malformed note was cleared")


# ============================================================ diagnosis wording

class DiagnosisWording(SafeTestCase):

    def diag(self, d):
        return allegro_eval.diagnose_timeout(d, "9-00000000", False, 5.0, time.time(), "")

    def state(self, d, age=0.0, **fields):
        path = write_state_file(d, **fields)
        if age:
            old = time.time() - age
            os.utime(path, (old, old))

    def test_f5_armed_no_is_worded_by_reason(self):
        d = self.make_iodir()
        self.state(d, session=self.start_epoch + 10, armed="no", reason="stopped")
        self.assertIn("stopped by ccbridgeunwatch", self.diag(d))
        for reason in ("done", "claimed", "tick", "claim-failed"):
            with self.subTest(reason):
                d = self.make_iodir()
                self.state(d, session=self.start_epoch + 10, armed="no", reason=reason)
                text = self.diag(d)
                self.assertIn("poller not armed (never armed, auto-arm failed, or stopped) "
                              "\u2014 type ccbridgewatch in Allegro or restart it", text)
                self.assertNotIn("ccbridgeunwatch", text)

    def test_f6_stale_state_without_a_comparable_session(self):
        base = list(self.procs)
        cases = [
            ("two allegro.exe", lambda: base * 2, "(2 allegro.exe running)"),
            ("start unknown", lambda: [dict(base[0], start_epoch=None)],
             "(1 allegro.exe running)"),
            ("none running", lambda: [], "(0 allegro.exe running)"),
            ("query failed", lambda: None, "(allegro.exe could not be listed)"),
        ]
        for name, procs, count in cases:
            for session in (self.start_epoch + 10, self.start_epoch - 86400):
                with self.subTest(name, session=session):
                    self.procs = procs()
                    d = self.make_iodir()
                    self.state(d, age=120, session=session)
                    text = self.diag(d)
                    self.assertIn("heartbeat is 120s old; cannot tell whether it belongs to "
                                  "the running Allegro " + count, text)
                    self.assertNotIn("main window", text)
                    self.assertNotIn("not processing messages", text)
                    self.assertNotIn("hung", text)

    def test_f6_one_comparable_allegro_still_reports_a_blocked_main_window(self):
        d = self.make_iodir()
        self.state(d, age=120, session=self.start_epoch + 10)
        self.assertIn("not processing messages", self.diag(d))

    ORPHAN = ("held by allegro.exe: a v1 bridge may still be executing an earlier request, "
              "or v1 leaked its load() handle after an error. If it persists, restart "
              "Allegro or deploy ccbridge.il v2.")

    def test_f7_orphan_held_by_allegro_wording(self):
        self.assertEqual(allegro_eval._orphan_hint([(77, "allegro.exe")]), self.ORPHAN)
        d = self.make_iodir()
        req = os.path.join(d, "req.il")
        with open(req, "w") as fh:
            fh.write('ccBridgeSeq = "old"\nt\n')
        with mock.patch.object(allegro_eval, "REMOVE_BUDGET", 0.2), \
                mock.patch.object(bridge_io, "holders", lambda _p: [(77, "allegro.exe")]):
            with open(req, "rb"):
                with self.assertRaises(allegro_eval.BridgeError) as cm:
                    allegro_eval.evaluate("count", iodir=d, send=False, timeout=5)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("NOT SENT: an earlier req.il"), msg)
        self.assertTrue(msg.endswith(self.ORPHAN), msg)


# ============================================================ interrupt at install

class InterruptAtInstall(FakeCase):

    def test_keyboard_interrupt_right_after_atomic_write_withdraws(self):
        d = self.make_iodir()
        self.start_fake(d, "v2", armed=False)
        real = bridge_io.atomic_write

        def install_then_interrupt(iodir, final, *a, **k):
            data = real(iodir, final, *a, **k)
            if final == "req.il":
                self.assertTrue(os.path.exists(os.path.join(iodir, "req.il")))
                raise KeyboardInterrupt
            return data
        with mock.patch.object(bridge_io, "atomic_write", install_then_interrupt):
            with self.assertRaises(KeyboardInterrupt):
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=5)
        self.assertFalse(os.path.exists(os.path.join(d, "req.il")),
                         "an interrupt between install and try left the request behind")
        self.assertEqual(allegro_eval._INFLIGHT, {})

    def test_refused_install_is_not_sent_and_withdraws_nothing(self):
        d = self.make_iodir()

        def refuse(iodir, final, *a, **k):
            raise bridge_io.WriteRefused(PermissionError(13, "denied"), [])
        called = []
        with mock.patch.object(bridge_io, "atomic_write", refuse), \
                mock.patch.object(allegro_eval, "withdraw",
                                  lambda *a, **k: called.append(a) or allegro_eval.Verdict(
                                      "UNKNOWN", "UNKNOWN: should not be here")):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate("count", iodir=d, send=False, timeout=5)
        self.assertTrue(str(cm.exception).startswith("NOT SENT: req.il could not be installed"),
                        str(cm.exception))
        self.assertEqual(called, [], "a request that was never installed was withdrawn")
        self.assertEqual(allegro_eval._INFLIGHT, {})


# ============================================================ path guard forms

class LiveGuardForms(SafeTestCase):

    def test_prefixed_and_loopback_forms_are_the_live_dir(self):
        with mock.patch.dict(os.environ, {"COMPUTERNAME": "TESTHOST"}):
            forms = [
                r"\\?\C:\SPB_Data\ccbridge",
                r"\\.\C:\SPB_Data\ccbridge",
                r"\\?\c:\spb_data",
                r"\\?\UNC\localhost\c$\SPB_Data\ccbridge",
                r"\\localhost\c$\SPB_Data\ccbridge",
                r"\\LOCALHOST\C$\spb_data\ccbridge",
                r"\\127.0.0.1\c$\SPB_Data\ccbridge",
                r"\\::1\c$\SPB_Data\ccbridge",
                r"\\testhost\c$\SPB_Data\ccbridge",
                r"\\TestHost\C$\SPB_Data",
                "//localhost/c$/SPB_Data/ccbridge",
            ]
            # The pure check first, with no subTest: if it is broken for any
            # form, the test stops here, before guard_path's realpath or
            # read_state could touch the live directory.
            for form in forms:
                self.assertTrue(bridge_io._under_live_root(form), form)
            for form in forms:
                with self.assertRaises(bridge_io.LiveDirRefused, msg=form):
                    bridge_io.guard_path(form)
            for form in forms[:3]:
                with self.assertRaises(bridge_io.LiveDirRefused, msg=form):
                    bridge_io.read_state(form + r"\poller.state", "X")

    def test_other_hosts_and_temp_paths_are_not_rewritten(self):
        for form in (r"\\otherhost\c$\SPB_Data", r"\\localhost\share\SPB_Data",
                     r"\\localhost\cc$\SPB_Data"):
            with self.subTest(form):
                self.assertFalse(bridge_io._under_live_root(form))
        d = self.make_iodir()
        bridge_io.guard_path("\\\\?\\" + d)                   # a temp dir stays allowed
        self.assertEqual(bridge_io._local_form("\\\\?\\" + d).lower(), d.lower())


# ============================================================ live harness (not run)

class LiveHarnessRefuses(SafeTestCase):
    """tests/live_v2.py is never run offline; only its refusals are checked."""

    def setUp(self):
        super().setUp()
        import live_v2
        self.live = live_v2
        p = mock.patch.object(bridge_io, "running_allegro",
                              side_effect=AssertionError("process query before refusal"))
        p.start()
        self.addCleanup(p.stop)

    def run_main(self, argv):
        with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            return self.live.main(argv)

    def test_refuses_without_all_three_flags(self):
        for argv in ([], ["--live"], ["--live", "--pid", "5"], ["--pid", "5", "--drawing", "b"],
                     ["--live", "--drawing", "b"]):
            with self.subTest(argv):
                self.assertEqual(self.run_main(argv), 2)

    def test_refuses_under_the_test_switch(self):
        self.assertEqual(self.run_main(["--live", "--pid", "5", "--drawing", "b"]), 2)

    def test_refuses_an_unsafe_drawing_name(self):
        self.assertEqual(self.run_main(["--live", "--pid", "5", "--drawing", 'x") t("']), 2)

    L3 = ["--live", "--pid", "5", "--drawing", "b", "--phase", "l3"]

    def test_l3_refuses_without_a_second_pid(self):
        with mock.patch.dict(os.environ, {"CCBRIDGE_TEST": "0"}):
            for argv in (self.L3, self.L3 + ["--pid2", "5"], self.L3[:-2] + ["--steps", "L16"]):
                with self.subTest(argv):
                    self.assertEqual(self.run_main(argv), 2)
        self.assertEqual(self.run_main(self.L3 + ["--pid2", "6"]), 2, "the test switch is on")

    def test_l3_gate_wants_exactly_the_processes_and_owner_of_the_step(self):
        import argparse
        args = argparse.Namespace(pid=5, pid2=6, drawing="b.brd", iodir=self.make_iodir(),
                                  send=False)
        cases = [("L15", [5, 6], [5], True), ("L15", [5], [5], False),
                 ("L15", [5, 6, 7], [5], False), ("L15", [5, 6], [6], False),
                 ("L16", [5, 6], [], False), ("L17", [6], [6], True),
                 ("L17", [5, 6], [6], False), ("L17", [7], [7], False),
                 ("L4", [5], [], True), ("L4", [5, 6], [5], False)]
        for step, running, owner, allowed in cases:
            with self.subTest(step=step, running=running, owner=owner), \
                    mock.patch.dict(os.environ, {"CCBRIDGE_TEST": "0"}), \
                    mock.patch.object(bridge_io, "running_allegro",
                                      lambda: [{"pid": p} for p in running]), \
                    mock.patch.object(self.live, "owner_pids", lambda _d: owner), \
                    mock.patch.object(self.live, "count_processes", lambda _n: 0), \
                    mock.patch.object(self.live, "probe_drawing", lambda *a: "C:/x/b.brd"):
                if allowed:
                    self.live.r0_gate(args, step)
                else:
                    with self.assertRaises(self.live.Refused):
                        self.live.r0_gate(args, step)

    def test_l_design_step_judges_the_counter(self):
        import argparse
        self.assertIn("L-design", self.live.PHASES["l2"])
        live = self.live.Live(argparse.Namespace(iodir=self.make_iodir(), skill="x.il",
                                                 send=False, drawing="Board_A.brd"))
        opened = "C:/x/Board_A.brd"

        def session(checks: bool):
            box = {"n": 0}

            def evaluate(code, design=None, **kw):
                if checks and design is not None and design.replace("\\", "/").lower() not in (
                        "board_a.brd", opened.lower()):
                    raise allegro_eval.BridgeError(f'NOT RUN: the open design is "{opened}"')
                box["n"] = 0 if code.endswith("ccbT_n = 0") else box["n"] + ("plus" in code)
                return {"status": "ok", "result": str(box["n"]), "warnings": []}
            return evaluate
        with mock.patch("sys.stdout"), \
                mock.patch.object(self.live, "probe_drawing", lambda *a: opened):
            for checks in (True, False):
                with mock.patch.object(allegro_eval, "evaluate", session(checks)):
                    self.assertEqual(live.step_Ldesign(), checks)

    def test_every_request_carries_the_drawing_guard(self):
        # axlGetDrawingName() returns the full path (seen live in phase l1), so the
        # guard compares only its file name.
        guard = self.live.guard_for("Board_A.brd")
        self.assertEqual(guard, 'unless( equal(lowerCase(car(last(parseString('
                                'axlGetDrawingName() "/\\\\")))) "board_a.brd") '
                                'error("ccbridge live test: wrong drawing"))\n')
        self.assertEqual(self.live.drawing_base("C:/x/y/Board_A.brd"), "Board_A.brd")
        self.assertEqual(self.live.drawing_base("C:\\x\\Board_A.brd"), "Board_A.brd")
        seen = []
        with mock.patch.object(allegro_eval, "evaluate",
                               lambda code, **kw: seen.append(code) or {"warnings": []}):
            import argparse
            live = self.live.Live(argparse.Namespace(
                iodir=self.make_iodir(), skill="x.il", send=False, drawing="Board_A.brd"))
            live.ev("t")
            live.ping()
        self.assertTrue(seen and all(code.startswith(guard) for code in seen))

    def test_l_scope_step_is_wired_and_judges_the_canary(self):
        import argparse
        self.assertIn("L-scope", self.live.PHASES["l2"])
        d = self.make_iodir()
        live = self.live.Live(argparse.Namespace(iodir=d, skill="x.il", send=False,
                                                 drawing="Board_A"))
        sent = []

        def harmless(code, **kw):
            sent.append(code)
            return {"status": "ok", "output": "", "result": "t", "claim": "1-2",
                    "warnings": []}

        def clobbering(code, **kw):
            path = re.search(r'ccb2_run = "([^"]+)"', code).group(1)
            with open(path, encoding="ascii") as fh:
                text = fh.read()
            os.remove(path)
            return {"status": "ok", "output": text, "result": "t", "claim": "1-3",
                    "warnings": []}
        with mock.patch("sys.stdout"):
            with mock.patch.object(allegro_eval, "evaluate", harmless):
                self.assertTrue(live.step_Lscope())
            with mock.patch.object(allegro_eval, "evaluate", clobbering):
                self.assertFalse(live.step_Lscope())
        for name in ("_run", "_out", "ccb2_run", "ccb2_out"):
            self.assertRegex(sent[0], name + r' = "[^"]*/ccbT-canary-[0-9a-f]{8}\.txt"')
        self.assertEqual([n for n in os.listdir(d) if n.startswith("ccbT-canary")], [])


# ============================================================ per-user IO directory

def same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


BAD_PROFILES = (None, "", "profile", r"\profile", "/profile", "C:", "C:profile",
                r"\\server\share\profile", r"%SystemDrive%\profile",
                *("C:" + root for root in ("\\", "/", "\\\\", "/\\/")))


class DefaultIoDir(FakeCase):

    def patch_env(self, **values) -> None:
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        for name, value in values.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value

    def empty_cwd(self) -> str:
        """Move into a fresh directory, so a CWD-relative write shows up there."""
        d = self.make_iodir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(d)
        return d

    def not_sent(self, **kw) -> str:
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate("t", send=False, timeout=0.2, **kw)
        text = str(cm.exception)
        self.assertTrue(text.startswith("NOT SENT:"), text)
        return text

    def test_default_is_per_user_and_per_machine(self):
        profile = os.environ["USERPROFILE"]
        self.assertTrue(same_path(os.path.dirname(os.path.dirname(allegro_eval.IO_DIR)), profile),
                        allegro_eval.IO_DIR)
        self.assertEqual(os.path.basename(os.path.dirname(allegro_eval.IO_DIR)), ".ccbridge")
        self.assertEqual(os.path.basename(allegro_eval.IO_DIR).lower(),
                         os.environ["COMPUTERNAME"].lower())
        self.assertFalse(allegro_eval.IO_DIR.lower().startswith(r"c:\spb_data"))
        # The name comes from Windows, not from a variable a host may have dropped.
        self.patch_env(COMPUTERNAME=None)
        self.assertEqual(bridge_io.default_iodir(), allegro_eval.IO_DIR)

    def test_unusable_profile_or_name_gives_no_directory(self):
        for bad in BAD_PROFILES:
            self.patch_env(USERPROFILE=bad)
            self.assertEqual(bridge_io.default_iodir(), "", repr(bad))
            self.assertEqual(bridge_io._profile_root(), "", repr(bad))
        profile = os.path.join(self.make_iodir(), "work a")
        self.patch_env(USERPROFILE=profile)
        self.assertEqual(bridge_io.default_iodir(), "", "the folder does not exist")
        open(profile, "w").close()
        self.assertEqual(bridge_io.default_iodir(), "", "a file is not a profile")
        os.remove(profile)
        os.mkdir(profile)
        for good in (profile, profile.replace("\\", "/"), profile + "\\"):
            self.patch_env(USERPROFILE=good)
            self.assertEqual(os.path.dirname(bridge_io.default_iodir()),
                             os.path.join(profile, ".ccbridge"))
        with mock.patch.object(bridge_io, "_computer_name", lambda: ""):
            self.assertEqual(bridge_io.default_iodir(), "")

    def test_import_without_a_profile_sends_nothing(self):
        # IO_DIR and evaluate()'s default are fixed at import: a fresh process.
        cwd = self.make_iodir()
        code = (f"import sys; sys.path.insert(0, {ROOT!r})\n"
                "import allegro_eval as ae\n"
                "print(repr(ae.IO_DIR))\n"
                "try: ae.evaluate('t', send=False, timeout=0.2)\n"
                "except ae.BridgeError as exc: print(exc)\n")
        for bad in (None, "", "profile"):
            env = {k: v for k, v in os.environ.items() if k.upper() != "USERPROFILE"}
            env.update({"CCBRIDGE_TEST": "1", "PYTHONDONTWRITEBYTECODE": "1"})
            if bad is not None:
                env["USERPROFILE"] = bad
            out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env,
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=60)
            lines = out.stdout.splitlines()
            self.assertEqual(lines[:1], ["''"], out.stdout + out.stderr)
            self.assertTrue(lines[1].startswith("NOT SENT:"), lines)
            self.assertEqual(os.listdir(cwd), [], repr(bad))

    def test_empty_iodir_is_not_sent_and_writes_nothing(self):
        cwd = self.empty_cwd()
        self.assertIn("USERPROFILE", self.not_sent(iodir=""))
        with mock.patch("sys.stderr") as err:
            self.assertEqual(allegro_eval.main(["t", "--iodir", "", "--no-send",
                                                "--timeout", "0.2"]), 2)
        printed = "".join(str(c.args[0]) for c in err.write.call_args_list if c.args)
        self.assertIn("NOT SENT:", printed)
        self.assertEqual(os.listdir(cwd), [])

    def test_missing_profile_folder_is_not_sent_and_not_created(self):
        cwd = self.empty_cwd()
        profile = os.path.join(self.make_iodir(), "no_such_user")
        # The folder was there at import and is gone now.
        with mock.patch.object(allegro_eval, "IO_DIR", os.path.join(profile, ".ccbridge", "X")):
            for spelling in (allegro_eval.IO_DIR, allegro_eval.IO_DIR.replace("\\", "/"),
                             allegro_eval.IO_DIR.upper() + "\\"):
                self.assertIn("no_such_user", self.not_sent(iodir=spelling))
        self.assertFalse(os.path.exists(profile), "the bridge must never create a profile folder")
        self.assertEqual(os.listdir(cwd), [])

    def test_profile_folder_made_by_powershell_later_is_not_used(self):
        # powershell.exe creates a missing profile folder by itself, and
        # allegro_status and find_sendcmd start it. The guard is off in the
        # child, or it would hide the bug; nothing there can start a program,
        # and every path is under the temp directory.
        profile = os.path.join(self.make_iodir(), "no_such_user")
        code = (
            "import os, sys\n"
            f"sys.path[:0] = [{ROOT!r}, {os.path.join(ROOT, 'tests')!r}]\n"
            "import mcp_server as ms, allegro_eval as ae, bridge_io as bio, _safety\n"
            "ae.subprocess = bio.subprocess = _safety.NoSubprocess()\n"
            "ae._trigger = lambda *a: ''\n"
            "ae._wait_response = lambda *a: None\n"
            "ae.WITHDRAW_LINGER = 0\n"
            "ms.find_sendcmd = lambda: 'fake.exe'\n"
            "def powershell():\n"
            "    os.makedirs(os.path.join(os.environ['USERPROFILE'], 'made_by_ps'), exist_ok=True)\n"
            "    return []\n"
            "bio.running_allegro = powershell\n"
            "print(os.path.join(os.environ['USERPROFILE'], '.ccbridge') in bio.LIVE_ROOTS)\n"
            "print(ms.tool_status({}))\n"
            "try: print(ms.tool_eval({'code': 't'}))\n"
            "except ae.BridgeError as exc: print('EVAL', exc)\n")
        env = dict(os.environ, USERPROFILE=profile, CCBRIDGE_TEST="0",
                   PYTHONDONTWRITEBYTECODE="1")
        out = subprocess.run([sys.executable, "-c", code], cwd=self.make_iodir(), env=env,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(os.listdir(profile), ["made_by_ps"], out.stdout + out.stderr)
        self.assertTrue(out.stdout.startswith("True\n"), "the guard still covers the profile")
        self.assertIn("IO directory: none -- no IO directory", out.stdout)
        self.assertIn("bridge: NOT responding -- NOT SENT:", out.stdout)
        self.assertIn("EVAL NOT SENT:", out.stdout)

    def test_default_directory_is_created_inside_an_existing_profile(self):
        self.short_linger()
        profile = self.make_iodir()
        self.patch_env(USERPROFILE=profile)
        io_dir = bridge_io.default_iodir()
        with mock.patch.object(allegro_eval, "IO_DIR", io_dir):
            for _ in range(2):                       # created, then already there
                with self.assertRaises(allegro_eval.BridgeError) as cm:
                    allegro_eval.evaluate("t", iodir=io_dir, send=False, timeout=0.2)
                self.assertTrue(str(cm.exception).startswith("NOT RUN:"), cm.exception)
        self.assertEqual(os.listdir(profile), [".ccbridge"])
        self.assertTrue(os.path.isfile(os.path.join(io_dir, "seq.counter")))

    def test_no_directory_never_means_the_current_directory(self):
        cwd = self.empty_cwd()
        write_state_file(cwd, session=self.start_epoch + 5)
        bridge_io.save_client_state(cwd, {"v1_stop": {
            "channel": "rw", "seq": "3-0000beef", "time": time.time(), "holders": [],
            "leftover": "held"}})
        for name in ("enable", "req.il", "out.tmp", "resp.txt", "resp.done"):
            with open(name, "w") as fh:
                fh.write("planted")
        before = {n: slurp(n) for n in os.listdir(cwd)}

        self.assertNotIn("session", allegro_eval.state_summary(""))
        self.assertIsNone(allegro_eval.v1_stop_line(""))
        with mock.patch.object(allegro_eval, "running_allegro_dirs", lambda: []):
            self.assertFalse(any(allegro_eval.transport_state("").values()))
        text = allegro_eval.diagnose_timeout("", "9-00000000", False, 5.0, time.time() - 9, "")
        self.assertIn("no IO directory", text)
        self.assertNotIn("poller", text)
        allegro_eval.clear("")

        import indexer
        import live_v2
        with mock.patch.object(allegro_eval, "IO_DIR", ""), \
                mock.patch.object(mcp_server, "find_sendcmd", lambda: "fake.exe"):
            status = mcp_server.tool_status({})
            with mock.patch("sys.stderr") as err:
                self.assertEqual(indexer.main(["--api-index", "--out", "x.json"]), 1)
        self.assertIn("NOT SENT:", "".join(str(c.args[0]) for c in err.write.call_args_list))
        self.assertIn("IO directory: none", status)
        self.assertIn("USERPROFILE", status)
        self.assertNotIn("present", status)
        self.assertNotIn("v2 session", status)
        self.assertNotIn("v1 stop note", status)
        self.assertIn("NOT SENT:", status)
        with self.assertRaises(allegro_eval.BridgeError):
            live_v2.probe_drawing("", False)
        self.assertEqual({n: slurp(n) for n in os.listdir(cwd)}, before)

    def test_status_names_the_directory_in_use(self):
        d = self.make_iodir()
        open(os.path.join(d, "enable"), "w").close()
        with mock.patch.object(allegro_eval, "IO_DIR", d), \
                mock.patch.object(mcp_server, "find_sendcmd", lambda: "fake.exe"), \
                mock.patch.object(mcp_server, "evaluate", lambda *a, **k: {
                    "result": "t", "warnings": []}):
            lines = mcp_server.tool_status({}).splitlines()
        self.assertIn(f"IO directory: {d}", lines)
        marker = [ln for ln in lines if ln.startswith("enable marker: ")]
        self.assertTrue(marker[0].startswith("enable marker: present in the IO directory"), marker)


class OldDirectoryHint(SafeTestCase):
    """A loaded ccbridge.il from before the move keeps polling the old directory."""

    PHRASE = "restart Allegro"

    def setUp(self):
        super().setUp()
        self.io, self.old = self.make_iodir(), self.make_iodir()
        for name, value in (("IO_DIR", self.io), ("OLD_IO_DIR", self.old)):
            p = mock.patch.object(allegro_eval, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.since = time.time() - 60
        self.old_state = write_state_file(self.old)
        self.touch(+5)

    def touch(self, offset: float) -> None:
        os.utime(self.old_state, (self.since + offset, self.since + offset))

    def diag(self, iodir=None, live=True) -> str:
        # Every path here is a temp directory, so the guard may be off.
        with mock.patch.dict(os.environ, {"CCBRIDGE_TEST": "0" if live else "1"}):
            return allegro_eval.diagnose_timeout(iodir or self.io, "9-00000000", False, 5.0,
                                                 self.since, "")

    def test_newer_old_state_is_reported_as_unverified(self):
        hits = [ln for ln in self.diag().splitlines() if self.old in ln]
        self.assertEqual(len(hits), 1, hits)
        for part in ("unverified", "ccbridge.il", self.PHRASE):
            self.assertIn(part, hits[0])

    def test_older_or_absent_old_state_is_not(self):
        self.touch(-5)
        self.assertNotIn(self.old, self.diag())
        os.remove(self.old_state)
        self.assertNotIn(self.old, self.diag())

    def test_custom_iodir_is_not_diagnosed_this_way(self):
        self.assertNotIn(self.old, self.diag(self.make_iodir()))

    def test_the_old_file_is_only_lstat_ed(self):
        real_open, real_stat = open, os.stat

        def watch(real):
            def call(path, *a, **k):
                if isinstance(path, str) and path.startswith(self.old):
                    raise AssertionError(f"touched {path}")
                return real(path, *a, **k)
            return call
        with mock.patch("builtins.open", watch(real_open)), \
                mock.patch.object(os, "open", watch(os.open)), \
                mock.patch.object(os, "stat", watch(real_stat)):
            self.assertIn(self.old, self.diag())

    def test_skipped_under_the_test_switch(self):
        seen = []
        real = os.lstat
        with mock.patch.object(os, "lstat", lambda p, *a, **k: seen.append(p) or real(p, *a, **k)):
            self.assertNotIn(self.old, self.diag(live=False))
        self.assertEqual([p for p in seen if str(p).startswith(self.old)], [])

    def test_the_old_directory_is_the_former_default(self):
        self.assertIn('OLD_IO_DIR = r"C:\\SPB_Data\\ccbridge"',
                      slurp(os.path.join(ROOT, "allegro_eval.py")))


class ProfileGuard(SafeTestCase):

    def live(self) -> str:
        return os.path.join(os.path.abspath(os.environ["USERPROFILE"]), ".ccbridge")

    def test_live_profile_directory_and_its_aliases_are_refused(self):
        live = self.live()
        drive, rest = live[0], live[3:]
        with mock.patch.dict(os.environ, {"COMPUTERNAME": "TESTHOST"}):
            forms = [live, live.upper(), live.replace("\\", "/"), live + r"\HOST\req.il",
                     "\\\\?\\" + live, "\\\\.\\" + live + r"\HOST",
                     f"\\\\?\\UNC\\localhost\\{drive}$\\{rest}",
                     f"\\\\localhost\\{drive}$\\{rest}", f"\\\\127.0.0.1\\{drive}$\\{rest}",
                     f"\\\\::1\\{drive}$\\{rest}", f"\\\\testhost\\{drive}$\\{rest}\\HOST"]
            # The pure check first, so a broken guard never reaches the disk.
            for form in forms:
                self.assertTrue(bridge_io._under_live_root(form), form)
            for form in forms:
                with self.assertRaises(bridge_io.LiveDirRefused, msg=form):
                    bridge_io.guard_path(form)
        d = self.make_iodir()
        with mock.patch.object(os.path, "realpath", lambda p, **k: live + r"\HOST"):
            with self.assertRaises(bridge_io.LiveDirRefused):
                bridge_io.guard_path(d)                       # a junction that leads there

    def test_neighbours_stay_allowed(self):
        self.assertFalse(bridge_io._under_live_root(self.live() + "2"))
        self.assertFalse(bridge_io._under_live_root(os.environ["USERPROFILE"]))
        bridge_io.guard_path(self.make_iodir())

    def test_patching_the_profile_does_not_move_the_guard(self):
        live = self.live()
        with mock.patch.dict(os.environ, {"USERPROFILE": self.make_iodir()}):
            for path in (live, r"C:\SPB_Data\ccbridge", allegro_eval.IO_DIR):
                self.assertTrue(bridge_io._under_live_root(path), path)
                with self.assertRaises(bridge_io.LiveDirRefused, msg=path):
                    bridge_io.guard_path(path)
            bridge_io.guard_path(bridge_io.default_iodir())   # the patched one is a temp dir


class SkillIoDir(SkillSource, SafeTestCase):

    def test_builds_the_same_path_as_python(self):
        body = self.defun_raw("ccBridgeDefaultDir")
        env = dict(re.findall(r'(ccb2_\w+) = getShellEnvVar\("(\w+)"\)', body))
        parts = re.search(r'return\(strcat\((ccb2_\w+) "([^"]*)" (ccb2_\w+)\)\)', body)
        self.assertIsNotNone(parts, body)
        self.assertEqual((env[parts.group(1)], env[parts.group(3)]),
                         ("USERPROFILE", "COMPUTERNAME"))
        built = (os.environ["USERPROFILE"] + parts.group(2) + os.environ["COMPUTERNAME"])
        self.assertTrue(same_path(built, bridge_io.default_iodir()), built)
        self.assertRegex(self.code(), r"(?m)^ccBridgeDir = ccBridgeDefaultDir\(\)$")
        self.assertNotIn("SPB_Data", self.comments_only_blanked())

    def test_unusable_profile_gives_nil_and_no_slash_is_rewritten(self):
        body = self.defun_raw("ccBridgeDefaultDir")
        built = body.index("return(strcat(")
        for guard in ("unless( and( stringp(ccb2_home) stringp(ccb2_host)) return(nil))",
                      "unless( and( greaterp(strlen(ccb2_home) 2) greaterp(strlen(ccb2_host) 0))"
                      " return(nil))",
                      'unless( equal(substring(ccb2_home 2 1) ":") return(nil))',
                      'unless( member(substring(ccb2_home 3 1) \'("/" "\\\\")) return(nil))'):
            self.assertIn(guard, body)
            self.assertLess(body.index(guard), built, guard)
        letters = re.search(r'unless\( index\("([A-Za-z]+)" substring\(ccb2_home 1 1\)\) '
                            r"return\(nil\)\)", body)
        self.assertEqual(len(set(letters.group(1))), 52)
        self.assertLess(letters.start(), built)
        for fn in ("parseString", "buildString", "rexReplace", "pcreReplace"):
            self.assertNotIn(fn, body)
        # A bare drive root: its .ccbridge would inherit access for other accounts.
        skip = body.index('while( member(substring(ccb2_home ccb2_i 1) \'("/" "\\\\")) '
                          "ccb2_i = plus(ccb2_i 1))")
        empty = body.index("when( greaterp(ccb2_i strlen(ccb2_home)) return(nil))")
        self.assertTrue(skip < empty < built)

    def test_a_missing_directory_never_names_a_real_path(self):
        # The load-time gate and anything else that builds a path without a
        # directory gets a name Windows cannot hold, not "/req.il" and no error.
        path = self.defun_raw("ccBridgePath")
        stand_in = re.search(r'strcat\(if\( ccBridgeDir ccBridgeDir "([^"]*)"\) "/" ccb2_name\)',
                             path)
        self.assertIsNotNone(stand_in, path)
        self.assertRegex(stand_in.group(1), r'[<>|?*]')

    def test_every_entry_point_stops_without_a_directory(self):
        first = {
            "ccBridgeEnsureDir": "unless( ccBridgeDir return(nil))",
            "ccBridgeWriteState": "unless( ccBridgeDir return(nil))",
            "ccBridgePollBody": "unless( ccBridgeDir return(t))",
            "ccBridgeExec": "unless( ccBridgeEnsureDir() return(nil))",
            "ccBridgeWatch": "unless( ccBridgeEnsureDir() return(ccBridgeNoDir()))",
        }
        for name, guard in first.items():
            with self.subTest(name):
                body = self.defun(name)
                statements = body[self.span(body, body.index("prog("))[0]:]
                statements = statements[statements.index(")") + 1:].lstrip()
                self.assertTrue(statements.startswith(guard), statements[:90])

    def test_directory_is_created_one_level_at_a_time(self):
        body = self.defun_raw("ccBridgeEnsureDir")
        parent = body.index('errset(createDir(strcat(getShellEnvVar("USERPROFILE") "/.ccbridge")))')
        gate = body.index("when( equal(ccBridgeDir ccBridgeDefaultDir())")
        leaf = body.index("errset(createDir(ccBridgeDir))")
        self.assertTrue(gate < parent < leaf < body.index("return(isDir(ccBridgeDir))"))
        self.assertEqual(body.count("createDir("), 2)

    def test_load_reports_a_missing_directory_once_and_still_registers(self):
        code = self.code()
        call = "unless( ccBridgeEnsureDir() ccBridgeNoDir())"
        self.assertEqual(code.count(call), 1)
        self.assertLess(code.index(call), code.index("axlCmdRegister("))
        self.assertEqual(code.count("ccBridgeNoDir()"), 2, "load and ccbridgewatch only")
        body = self.defun_raw("ccBridgeNoDir")
        self.assertIn("USERPROFILE", body)
        self.assertIn("COMPUTERNAME", body)
        self.assertIn("return(nil)", body)

    def test_change_log_records_the_move(self):
        raw = self.raw()
        entry = raw[raw.index("; 2026-12-23 "):raw.index("; 2026-09-19 ")]
        self.assertGreaterEqual(entry.count("[*]"), 4)
        for word in ("roaming", "0x5C", "USERPROFILE", "enable"):
            self.assertIn(word, entry)


# ============================================================ one owner per directory

OWN_REQUEST = "count"


class SingleOwner(FakeCase):
    """Two sessions on one IO directory: only the owner runs requests."""

    def pair(self, **kw) -> tuple[str, FakeAllegro, FakeAllegro]:
        """Two fakes with the same session id (measured: two Allegro that load
        in the same second get the same one), driven by hand, not by threads."""
        d = self.make_iodir()
        fakes = [FakeAllegro(d, "v2", session="1789000000", **kw) for _ in range(2)]
        for fake in fakes:
            self.addCleanup(fake.stop)
            if fake.own:
                fake._load()
        return d, fakes[0], fakes[1]

    @staticmethod
    def put(d: str, seq: str, code: str = OWN_REQUEST) -> None:
        bridge_io.atomic_write(d, "req.il", allegro_eval.wrap(code, seq), "req-t.tmp")

    def test_old_rule_shares_requests_and_new_rule_does_not(self):
        for owner, expected in ((False, [2, 2]), (True, [4, 0])):
            d, a, b = self.pair(owner=owner)
            for i in range(4):
                self.put(d, f"{i}-00000000")
                (b if i % 2 else a)._tick()
                (a if i % 2 else b)._tick()
            self.assertEqual([len(a.executed), len(b.executed)], expected, f"owner={owner}")

    def test_every_request_goes_to_the_owner(self):
        d = self.make_iodir()
        a = self.start_fake(d, session="1789000001")
        b = self.start_fake(d, session="1789000002")
        for _ in range(20):
            res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
            self.assertEqual(res["claim"].split("-")[0], "1789000001")
        self.assertEqual((a.counter, b.counter), (20, 0))

    def test_processes_racing_with_one_session_id_never_overlap(self):
        d = self.make_iodir()
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(5, mp_context=ctx) as pool:
            futs = [pool.submit(__import__("_workers").contend, d, "1789000000", 2.0)
                    for _ in range(5)]
            results = [f.result(timeout=60) for f in futs]
        self.assertEqual(sum(overlaps for _, overlaps in results), 0, results)
        self.assertGreater(sum(owned for owned, _ in results), 20, results)
        self.assertGreater(sum(1 for owned, _ in results if owned), 1, "nobody else got a turn")
        self.assertEqual([n for n in os.listdir(d) if n.startswith(("own-", "owner-"))], [])

    def test_a_killed_owner_can_be_replaced(self):
        d = self.make_iodir()
        flag = os.path.join(d, "holding.flag")
        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(target=__import__("_workers").hold_owner, args=(d, flag, 60))
        proc.start()
        self.addCleanup(proc.kill)
        deadline = time.time() + 30
        while not os.path.exists(flag) and time.time() < deadline:
            time.sleep(0.05)
        other = Ownership(d, "1789000000")
        self.assertFalse(other.own())
        info = bridge_io.read_owner(d)
        self.assertRegex(info["token"], r"^1789000000-\d+$")
        self.assertIn(proc.pid, [pid for pid, _ in info["holders"]])
        proc.kill()
        proc.join(10)
        self.assertTrue(other.own())
        other.release()
        self.assertIsNone(bridge_io.read_owner(d))

    def test_refused_session_touches_nothing_and_a_new_owner_discards(self):
        d = self.make_iodir()
        first = self.start_fake(d, armed=True)
        first.block_posts = True                     # alive, but req.il stays queued
        self.put(d, "7-00000000")
        with open(os.path.join(d, "run-1-1.il"), "w") as fh:
            fh.write("left by somebody")
        b = FakeAllegro(d, "v2")
        self.addCleanup(b.stop)
        b._load()
        b.trigger()
        self.assertEqual((b.armed, b.executed), (False, []))
        for name in ("run-1-1.il", "req.il"):
            self.assertTrue(os.path.exists(os.path.join(d, name)), name)
        first.stop()                                 # its process ends
        self.assertTrue(b.watch())
        for name in ("run-1-1.il", "req.il"):
            self.assertFalse(os.path.exists(os.path.join(d, name)), name)
        self.assertEqual(b.executed, [])

    def test_restart_overlap_takes_over_by_itself(self):
        d, old, new = self.pair()
        self.assertFalse(new.armed)
        old.stop()
        new._retry_at = 0
        new._tick()
        self.assertTrue(new.armed)
        self.assertEqual(bridge_io.read_owner(d)["token"], new.own.token)

    def test_retry_stops_when_the_owner_is_alive_or_after_twenty_ticks(self):
        d, old, new = self.pair()
        old.tick = 14
        os.utime(os.path.join(d, "poller.state"), (1, 1))
        new.retry_base = 1
        old._tick()                                  # the owner's heartbeat moves
        new._retry_at = 0
        new._tick()
        self.assertEqual((new.retry_left, new.armed), (0, False))
        d, old, new = self.pair()
        for _ in range(20):
            self.assertGreater(new.retry_left, 0)
            new._retry_at = 0
            new._tick()
        self.assertEqual((new.retry_left, new.armed), (0, False))

    def test_unwatch_inside_a_request_answers_first_then_releases(self):
        d = self.make_iodir()
        fake = self.start_fake(d)
        res = allegro_eval.evaluate("unwatch", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        deadline = time.time() + 5
        while bridge_io.read_owner(d) and time.time() < deadline:
            time.sleep(0.02)
        self.assertIsNone(bridge_io.read_owner(d))
        state = bridge_io.read_state(os.path.join(d, "poller.state"), "CCBRIDGE-STATE/1")
        self.assertEqual((state["reason"], state["armed"]), ("stopped", "no"))
        self.put(d, "9-00000000")
        fake.trigger()                               # sendcmd: still refused
        self.assertEqual(len(fake.executed), 1)
        self.assertTrue(fake.watch())
        res = allegro_eval.evaluate("unwatch+watch", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok")
        res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10)
        self.assertEqual(res["status"], "ok", "ccbridgewatch cancels the pending release")

    def test_sendcmd_only_session_acquires_once_unless_refused(self):
        d = self.make_iodir()
        a = FakeAllegro(d, "v2", armed=False)
        b = FakeAllegro(d, "v2", armed=False)
        for fake in (a, b):
            self.addCleanup(fake.stop)
        self.put(d, "1-00000000")
        a.trigger()
        self.assertEqual([seq for seq, _ in a.executed], ["1-00000000"], "it was not discarded")
        self.put(d, "2-00000000")
        b.trigger()
        a.stop()
        b.trigger()                                  # refused once: only ccbridgewatch helps
        self.assertEqual(b.executed, [])


class OwnerReport(SafeTestCase):

    def lock(self, d: str, text: str = "1789000000-1\n") -> str:
        path = os.path.join(d, "owner.lock")
        with open(path, "w", encoding="ascii", newline="\r\n") as fh:
            fh.write(text)
        return path

    def lines(self, d: str, holders=()) -> str:
        with mock.patch.object(bridge_io, "holders", lambda _p: list(holders)):
            return "\n".join(allegro_eval.owner_lines(d, self.procs))

    def test_owner_lock_is_read_strictly(self):
        d = self.make_iodir()
        self.assertIsNone(bridge_io.read_owner(d))
        self.lock(d)
        self.assertEqual(bridge_io.read_owner(d), {"token": "1789000000-1", "holders": []})
        for bad in ("", "x", "1-2-3\n", "1-1\nextra\n", "1-1 \x07\n", "9" * 400 + "-1\n"):
            self.lock(d, bad)
            self.assertEqual(bridge_io.read_owner(d)["token"], "", repr(bad))
        self.assertIsNone(bridge_io.read_owner(""))
        os.remove(self.lock(d))                       # no handle was left open

    def test_owner_is_named_with_its_process(self):
        d = self.make_iodir()
        self.assertIn("no Allegro owns", self.lines(d))
        self.lock(d)
        text = self.lines(d, [(4242, "Some Product Name")])
        for part in ("1789000000-1", "unverified", "Some Product Name (pid 4242)"):
            self.assertIn(part, text)
        self.assertNotIn("close", text, "pid 4242 is the running allegro.exe")
        text = self.lines(d)
        self.assertIn("left behind", text)
        self.assertIn("holder unknown", text)

    def test_a_child_that_inherited_the_handle_is_pointed_out(self):
        d = self.make_iodir()
        path = self.lock(d)
        with open(path):                             # held by this python process
            real = "\n".join(allegro_eval.owner_lines(d, self.procs))
        self.assertIn(f"pid {os.getpid()}", real)
        for text in (real, self.lines(d, [(777, "helper.exe")])):
            self.assertIn("not an Allegro", text)
            self.assertIn("close that program, then type ccbridgewatch", text)
        both = self.lines(d, [(777, "helper.exe"), (4242, "allegro.exe")])
        self.assertNotIn("close that program", both)

    def test_status_and_timeout_name_the_owner(self):
        d = self.make_iodir()
        self.lock(d)
        self.procs = self.procs * 2
        with mock.patch.object(allegro_eval, "IO_DIR", d), \
                mock.patch.object(bridge_io, "holders", lambda _p: [(4242, "allegro.exe")]), \
                mock.patch.object(mcp_server, "find_sendcmd", lambda: "fake.exe"), \
                mock.patch.object(mcp_server, "evaluate", lambda *a, **k: {
                    "result": "t", "warnings": []}):
            status = mcp_server.tool_status({})
            diag = allegro_eval.diagnose_timeout(d, "9-00000000", False, 5.0, time.time(), "")
        for text in (status, diag):
            self.assertIn("session 1789000000-1", text)
            self.assertIn("allegro.exe (pid 4242)", text)
            self.assertIn("ccbridgeunwatch in the owner, then ccbridgewatch in the other", text)
        self.assertNotIn("may claim requests", diag)


# ============================================================ design parameter

class DesignParameter(FakeCase):

    SEQ = "12-0badcafe"

    def not_sent(self, design, **kw) -> str:
        d = self.make_iodir()
        with self.assertRaises(allegro_eval.BridgeError) as cm:
            allegro_eval.evaluate(kw.pop("code", "t"), iodir=d, send=False, timeout=0.2,
                                  design=design, **kw)
        self.assertEqual(os.listdir(d), [], "nothing may touch the directory")
        text = str(cm.exception)
        self.assertTrue(text.startswith("NOT SENT:"), text)
        return text

    def answer(self, reply, design="Board_A.brd", code="count",
               check=True) -> tuple[str, dict | str]:
        """evaluate() against a hand-made reply: reply(seq) gives status, RESULT, OUTPUT."""
        d = self.make_iodir()
        sent = []

        def take(iodir, seq, _deadline):
            sent.append(slurp(os.path.join(iodir, "req.il")))
            os.remove(os.path.join(iodir, "req.il"))
            for name in ("resp.txt", "resp.done"):
                open(os.path.join(iodir, name), "w").close()
            status, result, output = (*reply(seq), "")[:3]
            return {"seq": seq, "status": status, "output": output, "result": result,
                    "bridge": "2", "claim": "1-1", "capture": "yes", "complete": True}
        with mock.patch.object(allegro_eval, "_wait_response", take):
            try:
                got = allegro_eval.evaluate(code, iodir=d, send=False, timeout=5, design=design,
                                            check=check)
            except allegro_eval.BridgeError as exc:
                got = str(exc)
        self.assertEqual([n for n in os.listdir(d) if n.startswith("resp")], [],
                         "the reply files are cleaned up either way")
        return sent[0], got

    def test_request_text_is_exact(self):
        path = "C:/work/Rev 2/Board_A.brd"
        for design, compared in (
                ("Board_A.brd", '(rindex(axlGetDrawingName() "/") "")) "/board_a.brd")'),
                (path, f'(axlGetDrawingName() "")) "{path.lower()}")')):
            text = allegro_eval.wrap("count\nt", self.SEQ, design=design)
            self.assertEqual(text.split("\n"), [
                f'ccBridgeSeq = "{self.SEQ}"',
                f"unless( equal(lowerCase(or{compared} "
                f'error("ccBridgeDesignMismatch {self.SEQ} %L" axlGetDrawingName()))',
                "or( errset( setq( ccBridgeRaw progn( count",
                "t",
                ")) t) setq( ccBridgeRaw 'ccBridgeReqError))", ""])
            self.assertEqual(req_check.check_text(text), [])

    def test_code_keeps_its_line_numbers_and_the_plain_wrapper(self):
        for code in ("count", "a\nb\n\nc", "\nb", "; note\nb", *self.HOSTILE):
            text = allegro_eval.wrap(code, self.SEQ, design="a.brd")
            lines = text.split("\n")
            for k, line in enumerate(code.rstrip().split("\n"), 1):
                self.assertTrue(lines[k + 1].endswith(line), f"line {k} of {code!r}")
            seq, _check, rest = text.split("\n", 2)
            self.assertEqual(seq + "\n" + rest.replace("progn( ", "progn(\n", 1),
                             allegro_eval.wrap(code, self.SEQ), repr(code))

    def test_backslashes_and_case_are_normalised_before_the_request(self):
        path = "C:/work/Sub/BOARD_A.brd"
        for design in (path.replace("/", "\\", 2), path.lower()):
            sent, got = self.answer(lambda seq: ("ok", "7"), design=design)
            self.assertIn(f'"{path.lower()}") error(', sent.split("\n")[1])
            self.assertNotIn("\\", sent)
            self.assertEqual(got["result"], "7")
        # A name that only looks like SKILL syntax or a format stays plain text.
        sent, _ = self.answer(lambda seq: ("ok", "t"), design="a')%s;(b.brd")
        self.assertIn('"/a\')%s;(b.brd") error(', sent)
        self.assertEqual(req_check.check_text(sent), [])

    def test_unusable_designs_are_not_sent(self):
        for bad in ("", " ", " a.brd", "a.brd ", 'a".brd', "a\n.brd", "a\t.brd", "a\x7f.brd",
                    "\u8a31.brd", "a" * 261, 5, b"a.brd", ["a.brd"], True):
            with self.subTest(repr(bad)[:20]):
                self.assertIn("design", self.not_sent(bad))
                self.assertIn("design", self.not_sent(bad, check=False))
        self.assertIn("legacy_wrap", self.not_sent("a.brd", legacy_wrap=True))

    # Texts that ran on the wrong design, or hid the answer, under an earlier
    # layout of the check (measured on 17.4), or would by their brackets alone.
    HOSTILE = (
        "#.(hC = 99)", "nil #.(hC = 99) )",
        "nil ; \f ) hC = 99)) t) progn(progn(progn(nil",
        "nil ; \\\nprogn(progn(progn(progn(progn(\n) hC = 99)) t) nil",
        "hC = 99 ; x \\", "+ 1", "\0", "hC = 99\rnil",
        "nil)\naxlSaveDesign()\nprogn(nil", "t)))) hC = 99", "(t", '"open', "/* open",
    )

    def test_line_two_is_the_check_and_nothing_else(self):
        expected = allegro_eval.wrap("t", self.SEQ, design="a.brd").split("\n")[1]
        self.assertTrue(expected.startswith("unless( ") and expected.endswith("))"))
        self.assertEqual(req_check._blank_strings_and_comments(expected)[1], [], expected)
        code = req_check._blank_strings_and_comments(expected)[0]
        self.assertEqual(SkillSource.span(code, 0), (len("unless"), len(code) - 1),
                         "one form, from the first character to the last")
        for code in self.HOSTILE:
            sent, got = self.answer(lambda seq: ("ok", "t"), design="a.brd", code=code,
                                    check=False)
            self.assertEqual(sent.split("\n")[1].replace(got["seq"], self.SEQ), expected,
                             repr(code))

    def test_code_evaluated_while_it_is_read_does_not_run_on_another_design(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        for code in ("#.count", "t\n#.count"):
            with self.assertRaises(allegro_eval.BridgeError) as cm:
                allegro_eval.evaluate(code, iodir=d, send=False, timeout=10, design="other.brd")
            self.assertTrue(str(cm.exception).startswith("NOT RUN:"), cm.exception)
            self.assertEqual(fake.counter, 0, repr(code))
        allegro_eval.evaluate("#.count", iodir=d, send=False, timeout=10, design="Board_A.brd")
        self.assertEqual(fake.counter, 1, "the payload does work on the right design")

    def test_the_right_design_changes_nothing_for_the_code(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        for code in ("print:one", "print:one\ntwo\n\nthree", "\nprint:one", "; note\nt", "error"):
            seen = []
            for design in (None, "Board_A.brd"):
                res = allegro_eval.evaluate(code, iodir=d, send=False, timeout=10, design=design)
                seen.append((res["status"], res["result"], res["output"], fake.executed[-1][1]))
            self.assertEqual(seen[0], seen[1], repr(code))
            self.assertEqual(seen[0][3], code.strip())

    def test_mismatch_evaluates_nothing_and_leaves_nothing(self):
        d = self.make_iodir()
        fake = self.start_fake(d, "v2")
        fake.leak_on_error = True                    # load() keeps the claimed file open
        for design, runs in (("board_a.BRD", True), ("C:/x/BOARD_A.brd", True),
                             ("other.brd", False), ("C:/temp/Board_A.brd", False)):
            before = fake.counter
            try:
                res = allegro_eval.evaluate("count", iodir=d, send=False, timeout=10,
                                            design=design)
                self.assertEqual(res["status"], "ok")
            except allegro_eval.BridgeError as exc:
                self.assertTrue(str(exc).startswith("NOT RUN:"), exc)
                self.assertIn("C:/x/Board_A.brd", str(exc))
            self.assertEqual(fake.counter - before, int(runs), design)
        res = allegro_eval.evaluate("error", iodir=d, send=False, timeout=10,
                                    design="Board_A.brd")
        self.assertEqual((res["status"], res["result"]), ("error", "see OUTPUT section"))
        deadline = time.time() + 5
        while any(n.startswith("run-") for n in os.listdir(d)) and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual([n for n in os.listdir(d) if n.startswith("run-")], [])
        self.assertEqual(fake.graves, [])

    @staticmethod
    def mismatch(seq: str, shown: str = '"C:/x/other.brd"') -> str:
        """OUTPUT as 17.4 writes it when line 2 raises."""
        return (f"*Error* ccBridgeDesignMismatch {seq} {shown}\n"
                '*Error* load: error while loading file - "C:/x/run-1-1.il" at line 2\n')

    def test_mismatch_is_not_run_and_names_both_designs(self):
        for shown in ('"C:/x/other.brd"', "nil", '"a\\"b"', '"\u8a31"', '""'):
            _, text = self.answer(lambda seq: ("error", "see OUTPUT section",
                                               self.mismatch(seq, shown)))
            self.assertTrue(text.startswith("NOT RUN:"), text)
            self.assertIn("Board_A.brd", text)
            self.assertNotIn("error while loading", text)
        _, text = self.answer(lambda seq: ("error", "see OUTPUT section", self.mismatch(seq)))
        self.assertIn('the open design is "C:/x/other.brd";', text)

    def test_other_answers_stay_answers(self):
        ordinary = (
            ("another seq", "error", lambda seq: self.mismatch("1-00000000")),
            ("a longer seq", "error", lambda seq: self.mismatch(seq + "0")),
            ("not at the start", "error", lambda seq: "printed first\n" + self.mismatch(seq)),
            ("status ok", "ok", lambda seq: self.mismatch(seq)),
        )
        for name, status, output in ordinary:
            with self.subTest(name):
                _, got = self.answer(lambda seq: (status, "x", output(seq)))
                self.assertIsInstance(got, dict, got)
                self.assertEqual((got["status"], got["result"]), (status, "x"))
        _, got = self.answer(lambda seq: ("error", "x", self.mismatch(seq)), design=None)
        self.assertEqual(got["status"], "error", "without design nothing is a mismatch")
        _, got = self.answer(lambda seq: ("ok", "ccBridgeReqError", "*Error* eval: undefined"))
        self.assertEqual(got["status"], "error", "a runtime error on the right design")

    def test_cli_and_mcp_pass_the_design_on(self):
        seen = []

        def fake(code, **kw):
            seen.append(kw.get("design"))
            return {"status": "ok", "output": "", "result": "t", "warnings": []}
        with mock.patch.object(allegro_eval, "evaluate", fake), mock.patch("sys.stdout"):
            allegro_eval.main(["t", "--design", "a.brd"])
            allegro_eval.main(["t"])
        with mock.patch.object(mcp_server, "evaluate", fake):
            for args in ({"design": "b.brd"}, {}, {"design": ""}):
                mcp_server.tool_eval({"code": "t", **args})
        self.assertEqual(seen, ["a.brd", None, "b.brd", None, ""])
        schema = next(t for t in mcp_server.TOOLS if t["name"] == "allegro_eval")["inputSchema"]
        self.assertEqual(schema["properties"]["design"]["type"], "string")
        self.assertEqual(schema["required"], ["code"])


# ============================================================ ownership in ccbridge.il

class SkillOwnership(SkillSource, SafeTestCase):

    def order(self, body: str, *parts: str) -> None:
        at = -1
        for part in parts:
            found = body.find(part, at + 1)
            self.assertGreater(found, at, f"{part!r} missing or out of order in:\n{body}")
            at = found

    def test_owner_is_an_open_port(self):
        self.assertIn("openportp(ccBridgeOwnPort)", self.defun("ccBridgeOwns"))

    def test_own_reserves_and_always_cleans_up(self):
        reserve = self.defun_raw("ccBridgeReserve")
        self.assertIn("ccb2_i 1000)", reserve)
        self.assertIn('when( car(errset(createDir(ccBridgePath(strcat("own-" ccb2_tok))))) '
                      "return(ccb2_tok))", reserve)
        own = self.defun_raw("ccBridgeOwn")
        self.order(own, "when( ccBridgeOwns() return(t))", "ccb2_tok = ccBridgeReserve()",
                   "unless( ccb2_tok return(nil))",
                   "ccb2_ok = car(errset(ccBridgeOwnAs(ccb2_tok)))",
                   'errset(deleteFile(ccBridgePath(strcat("owner-" ccb2_tok ".tmp"))))',
                   'errset(deleteDir(ccBridgePath(strcat("own-" ccb2_tok))))',
                   "return(ccb2_ok)")
        self.assertEqual(own.count("return("), 3, "no exit between reserving and cleaning up")
        self.assertEqual(self.code().count("deleteDir("), 1, "only its own reservation")

    def test_own_as_checks_every_step(self):
        body = self.defun_raw("ccBridgeOwnAs")
        self.order(
            body,
            "when( isFile(ccb2_lock) errset(deleteFile(ccb2_lock)))",
            "when( isFile(ccb2_lock) return(nil))",
            "errset(outfile(ccb2_tmp ",
            "ccb2_r = errset(renameFile(ccb2_tmp ccb2_lock))",
            "unless( and( ccb2_r car(ccb2_r)) return(nil))",
            "errset(infile(ccb2_lock))",
            "unless( ccBridgeTokenLine(ccb2_line ccb2_tok)",
            "return(nil)",
            "ccBridgeOwnPort = ccb2_p",
            "return(t)")
        a, b = self.span(body, body.index("unless( ccBridgeTokenLine("))
        self.assertIn("errset(close(ccb2_p))", body[a:b])
        self.assertEqual(self.code().count("ccBridgeOwnPort = ccb2_p"), 1)
        line = self.defun_raw("ccBridgeTokenLine")
        self.assertIn("equal(substring(ccb2_line 1 ccb2_n) ccb2_tok)", line)
        self.assertIn('not( index("0123456789" substring(ccb2_line plus(ccb2_n 1) 1)))', line)

    def test_state_is_written_only_by_the_owner(self):
        body = self.defun("ccBridgeWriteState")
        self.order(body, "unless( ccBridgeOwns() return(nil))", "outfile(")
        self.assertEqual(self.raw().count('ccBridgePath("poller.state")'), 2,
                         "one writer, and the retry that only reads its time")
        self.assertNotIn("outfile", self.defun("ccBridgeStateTime"))

    def test_takeover_is_for_owners(self):
        body = self.defun_raw("ccBridgeTakeover")
        self.order(body, "unless( ccBridgeOwns() return(nil))", "ccBridgeStartupSweep()",
                   'ccb2_req = ccBridgePath("req.il")', "errset(deleteFile(ccb2_req))",
                   "'ccBridgeStaleAny", 'ccBridgeWriteState("stale-pending")')
        self.assertEqual(self.code().count("ccBridgeStartupSweep()"), 1)
        watch = self.defun("ccBridgeWatch")
        self.order(watch, "ccBridgeReleasePending = nil",
                   "when( and( ccBridgeTimerId ccBridgeOwns()) return(t))",
                   "unless( ccBridgeOwns()", "unless( ccBridgeOwn() return(ccBridgeRefused()))",
                   "ccBridgeTakeover()", "ccBridgeRetryStop()", "axlUIWTimerAdd(")
        a, b = self.span(watch, watch.index("unless( ccBridgeOwns()"))
        self.assertTrue(a < watch.index("ccBridgeTakeover()") < b,
                        "arming what Exec acquired must not discard its request")

    def test_exec_looks_at_nothing_before_it_owns(self):
        body = self.defun_raw("ccBridgeExec")
        a, b = self.span(body, body.index("unless( ccBridgeOwns()"))
        gate = body[a:b + 1]
        self.order(gate, "unless( ccBridgeMayAcquire return(nil))",
                   'unless( isFile(ccBridgePath("req.il")) return(nil))',
                   "unless( ccBridgeOwn()", "ccBridgeRefused()", "return(nil)")
        for call in ("deleteFile", "ccBridgeStartupSweep", "ccBridgeTakeover", "TimerAdd"):
            self.assertNotIn(call, body)
        self.assertNotIn("req.il", body[:a])
        self.order(body[b:], 'unless( isFile(ccBridgePath("req.il")) return(nil))',
                   "ccBridgeIsStale()", "ccBridgeRun()")

    def test_a_refusal_is_final_for_exec_and_disarms(self):
        body = self.defun("ccBridgeRefused")
        self.order(body, "ccBridgeStopTimer()", "ccBridgeMayAcquire = nil", "return(nil)")
        code = self.code()
        self.assertEqual(re.findall(r"ccBridgeMayAcquire = (\w+)", code).count("t"), 1,
                         "only its initial value lets Exec acquire")
        self.assertIn("ccBridgeMayAcquire = nil", self.defun("ccBridgeUnwatch"))

    def test_release_comes_after_the_answer(self):
        body = self.defun("ccBridgeExec")
        self.order(body, "ccBridgeBusy = nil", "ccBridgeWriteState(ccb2_reason)",
                   "when( ccBridgeReleasePending ccBridgeFinishRelease())", "return(t)")
        unwatch = self.defun("ccBridgeUnwatch")
        a, b = self.span(unwatch, unwatch.index("if( ccBridgeBusy then"))
        self.order(unwatch[a:b + 1], "ccBridgeReleasePending = ccBridgeOwns()", "else",
                   "ccBridgeFinishRelease()")
        self.assertEqual(self.code().count("ccBridgeFinishRelease()"), 2)
        finish = self.defun_raw("ccBridgeFinishRelease")
        self.order(finish, 'ccBridgeWriteState("stopped")', "ccBridgeRelease()")
        release = self.defun_raw("ccBridgeRelease")
        self.order(release, "errset(close(ccBridgeOwnPort))", "ccBridgeOwnPort = nil",
                   'errset(deleteFile(ccBridgePath("owner.lock")))')

    def test_poll_stops_when_the_port_is_gone(self):
        body = self.defun("ccBridgePollBody")
        a, b = self.span(body, body.index("unless( ccBridgeOwns()"))
        self.order(body[a:b + 1], "ccBridgeStopTimer()", "axlMsgPut(", "return(t)")
        self.assertLess(b, body.index("ccBridgeSweepGraves()"))
        self.assertLess(b, body.index("isFile("))

    def test_retry_watches_the_owner_and_gives_up(self):
        start = self.defun("ccBridgeRetryStart")
        self.assertIn("ccBridgeRetryBase = ccBridgeStateTime()", start)
        self.assertIn("axlUIWTimerAdd(nil 3000 nil 'ccBridgeRetryTick)", start)
        self.assertIn("eq(ccb2_timerId ccBridgeRetryId)", self.defun("ccBridgeRetryTick"))
        body = self.defun_raw("ccBridgeRetryBody")
        alive = body.index("unless( equal(ccBridgeStateTime() ccBridgeRetryBase)")
        a, b = self.span(body, alive)
        self.order(body[a:b + 1], "ccBridgeRetryStop()", "axlMsgPut(", "return(t)")
        self.order(body[b:], "errset(deleteFile(ccb2_lock))", "unless( isFile(ccb2_lock)",
                   "ccBridgeRetryStop()", 'axlShellPost("ccbridgewatch")',
                   "unless( lessp(ccBridgeRetryCount 20)", "ccBridgeRetryStop()")
        self.assertIn("when( ccBridgeRetryId", self.defun("ccBridgeRetryStop"))

    def test_change_log_records_the_owner_rule(self):
        raw = self.raw()
        log = raw[raw.index("; 2026-12-23 "):raw.index("; 2026-09-19 ")]
        for word in ("owner.lock", "same session id", "createDir", "discards", "poller.state",
                     "ccbridgeunwatch"):
            self.assertIn(word, log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
