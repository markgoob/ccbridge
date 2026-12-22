# -*- coding: utf-8 -*-
"""送進 ccbridge 之前的 SKILL 請求檔守門。

寫這支是因為一個實際代價：`(if(...) ...)` 在 SKILL 裡是「把 if 的結果當函式呼叫」，
錯誤逃出了 ccBridgeExec 的 errset，把 bridge 卡在 busy 並鎖住 req.il，只能請人工復原。
每一個請求檔送出前都必須先過這裡。

接法：`allegro_eval.evaluate()` 在寫出 `req.il` 之前會呼叫 `check_text()`，被擋下
就丟 `BridgeError`、不寫檔也不觸發 sendcmd。也可以單獨當 CLI 用：

    python req_check.py path/to/req.il      # 通過 exit 0，否則 exit 1 並印出行號
"""

from __future__ import annotations

import io
import re
import sys

IDENT = re.compile(r'[A-Za-z0-9_]')
BOM = b'\xef\xbb\xbf'


# ============================================================ SKILL 讀取器
#
# `-`、`+` 檢查要知道每個運算子最後是不是落在被 quote 住的資料裡，這取決於 SKILL
# 讀取器怎麼切字、' ` , 各管到哪裡。下面是一個照實測讀法寫的小型讀取器：分詞，再用
# 一個不遞迴的剖析迴圈走一遍，替每個二元運算子記下它所在的情境。以下讀法都在 17.4 S024
# 與 25.1 S050 headless 實測過（lineread 單行檔再 load），兩版結果相同：
#
# 分詞
#   符號字元是字母、數字、_、?；\ 把下一個字元跳脫進符號（'(a \( b) 有三個元素，
#     q\uote 就是 quote，\'f 是名為 'f 的符號）。行尾的 \ 是續行，等於不存在
#     （'f\ 換行 (a-b) 得 (f (a - b))，q\ 換行 uote 也是 quote）。
#   @ 只能出現在符號開頭：'(x @a-b) 得 (x (\@a - b))；a@b、p@-q、a @ b 都是讀取錯誤。
#   數字可以是 1.5、1.、.5、1e-3、1.5e+3、0x1F、0b101、017，後面還可以接比例字尾：
#     10k 得 10000、1.5u 得 1.5e-06、1% 得 0.01、1a 得 1e-18（a 是 atto）。1e-3 是一個
#     浮點數，不是 1e 減 3；1e、1e-a、1_a、1k5 是讀取錯誤。
#   - 與 > 之間夾續行照樣是 ->（pl -\ 換行 > b 讀成 pl->b），~> 也一樣。
#   字串後面緊接 ( 是讀取錯誤（list('"s"(a-b))）。
#   $ % # 與對不上的 } 被略過（讀取器只印 illegal character / extra '}' ignored 警告），
#     不會隔開前後：'(a$-b)、'(a-#b)、'(a}-b) 都得 (a - b)，list('f$(c-d)) 是呼叫。
#     但前後有空白就隔開了：'(a $-b) 得 (a (- b))，list('f $(c-d)) 的 (c-d) 會求值。
#     # 緊接 ( 是陣列，不算在內。
#
# 剖析
#   運算子不分空白：'(no-form yes) 得 ((no - form) yes)，'(1-a) 得 (1 - a)、
#     '(x 1.5-a) 得 (x (1.5 - a))，數字在運算子左邊一樣是資料。
#   ' ` , ,@ 都只套在緊接的一個運算元上，運算元後面用 -> ~> . 串起來的整串也算在內，
#     -> ~> 前後隔空白、註解或換行也一樣（'pl -> b(c-d) 得 'funcall((pl->b) (c - d))），
#     . 前面要緊貼（'(pl. b) 得 (pl.b)，'(pl .b) 是讀取錯誤）。串的開頭可以是清單、
#     字串或 { }（'(x)->b(c-d)、'"s"->b(c-d)、'{x}->b(c-d) 都是資料），成員可以再帶
#     ' 或 `（'pl->b(c-d)->'e、'f1~>`g(c-d)）。其他二元運算子不算：'no-form 得 ('no - form)。
#   名稱緊接 ( 是呼叫，呼叫整個是一個運算元：'f(a-b) 得 (f (a - b))。名稱與 ( 之間有空白、
#     註解，或被丟掉的逗號，就不是呼叫：'f (a-b)、'f/**/(a-b)、'f,(a-b) 的 (a-b) 會求值。
#   清單、呼叫、{ } 後面緊接 ( 是另一個元素：list('f(x)(a-b)) 得 list('(f x) (a - b))，
#     '(x)(a-b)、'{x}(a-b) 也一樣。
#   ' 與運算元之間可以有空白、註解、續行，以及：
#     前置運算子 ! ~ -        '-f(a-b) 得 (- (f (a - b)))
#     讀取器丟掉的 # $ % ] }  '#f(a-b)、'$f(a-b)、']f(a-b) 都得 (f (a - b))
#     反引號、逗號、再一個 '  見下面情境的規則
#   字串會擋住 quote：'"s" a-b 的 quote 套在字串上，a-b 是另一個運算式。
#   # 緊接 ( 是陣列字面值，裡面全是資料，反引號與逗號都不處理（`(x '(y #(q ,(n-1))))
#     的陣列元素是 ,(n - 1)）；# 與 ( 之間有空白時 # 被丟掉，list(# (a-b)) 得 list((a - b))。
#   quote 形式：quote( ) 呼叫與 (quote …) 清單的內容是資料。(quote 前面的逗號在沒有
#     反引號時被丟掉，(,quote (a-b)) 得 (a - b)，(#quote a-b)、(,}quote (p-4)) 也還是
#     quote 形式；("s" quote a-b) 的 quote 只是清單元素，(quote/(a-b)) 是除法。
#     沒有反引號時 ,@ 的 @ 併進後面的名稱：(,@quote a-b) 得 (\@quote (a - b))。
#
# 情境
#   反引號加一層；' 記下它所在的層數；逗號減一層，並拿掉在這一層之內打開的 quote：
#     `(x ',(n-1)) 得 (x '4)（逗號交回外層反引號求值），'`,(n-1) 得 `,(n - 1)
#     （逗號屬於被 quote 住的反引號，整段還是資料）。外面沒有反引號的逗號被丟掉：
#     ',(n-1) 得 (n - 1)。還有任何 quote 在作用中，就是資料。
#   外層沒有 quote 的反引號範本不檢查：`(a ,n-1) 在 n = 5 時得 (a (5 - 1))，但巨集範本
#     本來就會放留待求值的運算式。

_SYMBOL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                          "0123456789_?")
_DIGITS = frozenset("0123456789")
# 數字本體加比例字尾；後面若還緊接符號字元，整段當作一個（讀不進來的）數字。
_NUMBER = re.compile(r"0[xX][0-9A-Fa-f]+|0[bB][01]+"
                     r"|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[YZEPTGMKkmunpfazy%]?")
_TWO_CHAR_OPS = frozenset(("==", "!=", "<=", ">=", "&&", "||", "**"))
_CHAIN_OPS = frozenset(("->", "~>", "."))
_PREFIX_ONLY = frozenset(("!", "~"))
_VALUE_KINDS = frozenset(("sym", "num", "str", ")", "]", "}"))
_IGNORED_CHARS = frozenset("$%#")
_OPEN = {"(": ")", "[": "]", "{": "}"}

# 符號（sym）、數字（num）、字串（str）、括號、' ` ,（含 ,@）、被丟掉的字元（drop：
# # $ % 與單獨的 @）、運算子（op）。每個 token 是 (種類, 開頭, 結尾, 緊貼, 值)；
# 緊貼代表和前一個 token 之間沒有空白或註解（續行不算隔開）。符號的值是去掉跳脫與
# 續行之後的名稱。


def _continuation(t: str, i: int) -> int:
    """i 處是續行（\\ 加換行）就回它的長度，否則回 0。"""
    if t.startswith('\\\n', i):
        return 2
    if t.startswith('\\\r\n', i):
        return 3
    return 0


def _symbol_end(t: str, i: int):
    """從 i 讀一個符號，回傳 (結尾, 名稱)。@ 只在開頭合法，中間出現是讀取錯誤，
    這裡照樣收進名稱，讓整段被當成一個名稱。"""
    n = len(t)
    name = []
    j = i
    while j < n:
        ch = t[j]
        if ch == '\\':
            k = _continuation(t, j)
            if k:
                j += k
                continue
            name.append(t[j + 1] if j + 1 < n else '\\')
            j += 2
            continue
        if ch in _SYMBOL_CHARS or ch == '@':
            name.append(ch)
            j += 1
            continue
        break
    return min(j, n), ''.join(name)


def _tokenize(t: str) -> list:
    toks = []
    n = len(t)
    i = 0
    glued = False
    while i < n:
        c = t[i]
        if c == '\\':
            k = _continuation(t, i)
            if k:
                i += k
                continue
        if c.isspace():
            i += 1
            glued = False
            continue
        if c == ';':
            j = t.find('\n', i)
            i = n if j < 0 else j
            glued = False
            continue
        if c == '/' and t.startswith('/*', i):
            j = t.find('*/', i + 2)
            i = n if j < 0 else j + 2
            glued = False
            continue
        start = i
        if c == '"':
            j = i + 1
            while j < n and t[j] != '"':
                j += 2 if t[j] == '\\' else 1
            i = min(j + 1, n)
            toks.append(("str", start, i, glued, None))
        elif c in _DIGITS or (c == '.' and i + 1 < n and t[i + 1] in _DIGITS
                              and not (glued and toks and toks[-1][0] in _VALUE_KINDS)):
            i, _ = _symbol_end(t, _NUMBER.match(t, i).end())
            toks.append(("num", start, i, glued, None))
        elif c in _SYMBOL_CHARS or c == '\\' or (
                c == '@' and i + 1 < n and (t[i + 1] in _SYMBOL_CHARS or t[i + 1] == '\\')):
            i, name = _symbol_end(t, i)
            toks.append(("sym", start, i, glued, name))
        elif c == ',':
            i += 2 if t.startswith(',@', i) else 1
            toks.append((",", start, i, glued, t[start:i]))
        elif c in "()[]{}'`":
            i += 1
            toks.append((c, start, i, glued, None))
        elif c in "#$%@":
            i += 1
            toks.append(("drop", start, i, glued, c))
        else:
            j = i + 1
            if c in '-~':
                while _continuation(t, j):
                    j += _continuation(t, j)
                if j < n and t[j] == '>':
                    i = j + 1
                    toks.append(("op", start, i, glued, c + '>'))
                    glued = True
                    continue
            i += 2 if t[i:i + 2] in _TWO_CHAR_OPS else 1
            toks.append(("op", start, i, glued, t[start:i]))
        glued = True
    return toks


def _quote(ctx):
    return ctx[0], ctx[1] + (ctx[0],)


def _backquote(ctx):
    return ctx[0] + 1, ctx[1]


def _comma(ctx):
    depth = ctx[0] - 1
    return depth, tuple(q for q in ctx[1] if q <= depth)


# 情境是 (反引號層數, 作用中的 quote 各自打開時的層數)。陣列裡沒有層數，全是資料。
_TOP = (0, ())
_ARRAY = (0, (0,))


def _match_brackets(toks: list):
    """每個開括號對應的閉括號位置（沒閉上就是 len(toks)），以及對不上的閉括號。
    閉括號只和最內層的開括號配對；對不上的當作被丟掉（'}f(a-b)、']f(a-b) 實測如此）。"""
    n = len(toks)
    match = {}
    stray = set()
    stack = []
    for idx, tok in enumerate(toks):
        kind = tok[0]
        if kind in _OPEN:
            stack.append(idx)
        elif kind in (")", "]", "}"):
            if stack and _OPEN[toks[stack[-1]][0]] == kind:
                match[stack.pop()] = idx
            else:
                stray.add(idx)
    for idx in stack:
        match[idx] = n
    return match, stray


def _list_head(toks: list, i: int, end: int, ctx, stray: set, dropped: set):
    """i 處的 ( 開頭是不是 (quote …)：回傳 (清單內容的情境, 從哪個 token 開始讀)。"""
    j = i + 1
    while j < end and (j in stray or (toks[j][0] == "," and ctx[0] == 0)
                       or (toks[j][0] == "drop" and not _array_at(toks, j))):
        if toks[j][0] == ",":
            dropped.add(j)
        j += 1
    if j < end and _is_quote(toks, j, dropped):
        # quote 後面接二元運算子就是算術：(quote/(a-b)) 得 (quote / (a - b))、
        # (quote +a-b) 得 ((quote + a) - b)。但前面隔空白、後面緊貼的 - 是負號，開始下一個
        # 元素：(quote -a-b) 得 '((- a) - b)，list(a -b) 得 list(a (- b))。中間夾的 $ % # }
        # 被略過：(quote}/(a-b)) 照樣是除法，(quote$ a-b) 照樣是 quote 形式。
        k = j + 1
        while k < end and _ignored(toks, k, stray):
            k += 1
        nxt = toks[k] if k < end else None
        glued = nxt is not None and all(toks[m][3] for m in range(j + 1, k + 1))
        unary_minus = (nxt is not None and nxt[0] == "op" and nxt[4] == "-" and not glued
                       and k + 1 < end and toks[k + 1][3])
        if nxt is None or unary_minus or not ((nxt[0] in ("(", "[") and glued)
                                              or (nxt[0] == "op" and nxt[4] not in _PREFIX_ONLY)):
            return _quote(ctx), j + 1
    return ctx, i + 1


def _is_quote(toks: list, j: int, dropped: set) -> bool:
    """toks[j] 是不是符號 quote。外面沒有反引號時 ,@ 的逗號被丟掉、@ 併進後面的名稱：
    list(',@f(a-b)) 實測得 list('(\\@f (a - b)))，所以緊接在被丟掉的 ,@ 後面的 quote
    是 @quote。dropped 是被丟掉的逗號位置；反引號裡的 ,@quote( ) 照樣是 quote。"""
    if toks[j][0] != "sym" or toks[j][4] != "quote":
        return False
    return not (j - 1 in dropped and toks[j - 1][4] == ",@" and toks[j][3])


def _array_at(toks: list, i: int) -> bool:
    return (toks[i][0] == "drop" and toks[i][4] == "#" and i + 1 < len(toks)
            and toks[i + 1][0] == "(" and toks[i + 1][3])


def _ignored(toks: list, k: int, stray: set) -> bool:
    """toks[k] 是讀取器略過、不會隔開前後的字元：$ % #（illegal character ignored；#( 是
    陣列，不算）與對不上的 }（extra '}' ignored）。實測 '(a$-b)、'(a#-b)、'(a}-b)、
    '(a-%b)、'(1$-a) 都是減法，list('f$(c-d))、list('f}(c-d)) 是呼叫；前後只要有空白就隔開了：
    '(a $-b) 得 (a (- b))，list('f $(c-d)) 得 list('f (c - d))。"""
    tok = toks[k]
    return ((tok[0] == "drop" and tok[4] in _IGNORED_CHARS and not _array_at(toks, k))
            or (tok[0] == "}" and k in stray))


def _skip_ignored(toks: list, k: int, step: int, stray: set):
    """從 k 往 step 方向跳過緊貼的被略過字元，回傳第一個不是被略過字元的位置；中間只要有空白
    或註解（不緊貼）就回 None。往前跳時 k 是那個字元本身的位置。"""
    n = len(toks)
    while 0 <= k < n and _ignored(toks, k, stray):
        if not (toks[k][3] if step < 0 else (k + 1 < n and toks[k + 1][3])):
            return None
        k += step
    return k if 0 <= k < n else None


def _call_paren(toks: list, i: int, stray: set):
    """名稱 toks[i] 緊接（中間只能夾被略過的字元）的 ( 或 [ 的位置；不是呼叫就回 None。"""
    if i + 1 >= len(toks) or not toks[i + 1][3]:
        return None
    j = _skip_ignored(toks, i + 1, 1, stray)
    if j is None or toks[j][0] not in ("(", "["):
        return None
    return j


_EXPECT, _AFTER = 0, 1


def _read(toks: list, brackets=None) -> dict:
    """走一遍 token，回傳 {二元運算子位置: (是否在 quote 住的資料裡, 直接被 quote 的左運算元)}。

    第二項只在左運算元是 ' 直接套上的單一名稱時有值（'no-form 那種）。每一層括號是一個
    frame：[結尾, 情境, 前置堆疊, 狀態, 剛放上 quote, 直接被 quote 的名稱]。前置堆疊放
    ' ` , 帶來的情境，套到下一個運算元（連同後面的 -> ~> . 串）為止。
    """
    n = len(toks)
    match, stray = brackets or _match_brackets(toks)
    ops = {}
    dropped = set()
    frames = [[n, _TOP, [], _EXPECT, False, None]]
    i = 0
    while True:
        f = frames[-1]
        if i >= f[0]:
            if len(frames) == 1:
                return ops
            frames.pop()
            i = f[0] + 1
            p = frames[-1]
            p[3], p[4], p[5] = _AFTER, False, None
            continue
        if i in stray:
            i += 1
            continue
        kind = toks[i][0]
        if f[3] == _AFTER:
            if kind == "op" and toks[i][4] not in _PREFIX_ONLY:
                if toks[i][4] in _CHAIN_OPS and f[2]:
                    # -> ~> . 串：前置的 ' ` , 連同串起來的成員一起管。
                    ops[i] = (bool(f[2][-1][1]), None)
                else:
                    ops[i] = (bool(f[1][1]), f[5])
                    f[2].clear()
                f[3], f[4], f[5] = _EXPECT, False, None
                i += 1
                continue
            if kind == "[":
                # 緊接的 [ ] 是取元素，算在同一個運算元裡。
                ctx = f[2][-1] if f[2] else f[1]
                frames.append([match[i], ctx, [], _EXPECT, False, None])
                i += 1
                continue
            if _ignored(toks, i, stray):
                i += 1        # 讀取器略過的 $ % #，不結束運算元（對不上的 } 在上面已略過）
                continue
            f[2].clear()
            f[3], f[4], f[5] = _EXPECT, False, None
        ctx = f[2][-1] if f[2] else f[1]
        if kind == "'":
            f[2].append(_quote(ctx))
            f[4] = True
        elif kind == "`":
            f[2].append(_backquote(ctx))
            f[4] = False
        elif kind == ",":
            if ctx[0]:
                f[2].append(_comma(ctx))
                f[4] = False
            else:
                dropped.add(i)    # 外面沒有反引號的逗號被丟掉（',(n-1) 得 (n - 1)）。
        elif kind == "drop":
            if _array_at(toks, i):
                frames.append([match[i + 1], _ARRAY, [], _EXPECT, False, None])
                i += 2
                continue
        elif kind == "op":
            f[4] = False      # 前置運算子 ! ~ -，或讀取錯誤的其他運算子
        elif kind == "sym" and _call_paren(toks, i, stray) is not None:
            # 呼叫或取元素；quote( ) 的引數是資料。名稱與 ( 之間可以夾被略過的 $ % }。
            j = _call_paren(toks, i, stray)
            inner = ctx
            if toks[j][0] == "(" and _is_quote(toks, i, dropped):
                inner = _quote(ctx)
            frames.append([match[j], inner, [], _EXPECT, False, None])
            i = j + 1
            continue
        elif kind in ("sym", "num", "str"):
            f[3] = _AFTER
            f[5] = i if (kind == "sym" and f[4]) else None
            f[4] = False
        elif kind == "(":
            inner, start = _list_head(toks, i, match[i], ctx, stray, dropped)
            frames.append([match[i], inner, [], _EXPECT, False, None])
            i = start
            continue
        elif kind in ("{", "["):
            frames.append([match[i], ctx, [], _EXPECT, False, None])
        i += 1


def _hyphen_problems(text: str, code: str) -> list[str]:
    """名稱旁邊緊貼 - 或 + 的兩種錯：'no-form（執行時報錯）與資料裡的 a-b（靜默變形）。"""
    def lineno(off):
        return code.count('\n', 0, off) + 1

    def src(tok):
        return text[tok[1]:tok[2]]

    toks = _tokenize(text)
    brackets = _match_brackets(toks)
    stray = brackets[1]
    ops = _read(toks, brackets)
    named = ("sym", "num")

    def operands(i):
        """i 處的 - 或 + 兩邊緊貼的名稱或數字位置，中間可以夾被略過的 $ % }；不是就回 None。"""
        if toks[i][4] not in ("-", "+") or not toks[i][3] or i == 0 or i + 1 >= len(toks) \
                or not toks[i + 1][3]:
            return None
        left = _skip_ignored(toks, i - 1, -1, stray)
        right = _skip_ignored(toks, i + 1, 1, stray)
        if left is None or right is None or toks[left][0] not in named \
                or toks[right][0] not in named:
            return None
        return left, right

    problems = []
    seen = set()              # 已用第一種訊息報過的名稱：同一個名稱只報一次
    for i in sorted(ops):
        quoted, direct = ops[i]
        pair = operands(i)
        if direct is None or pair is None or pair[0] != direct:
            continue
        name, op, right = toks[direct], toks[i], toks[pair[1]]
        seen.add(direct)
        problems.append("line %d: %r - SKILL reads the arithmetic form ('%s %s %s),"
                        " not one symbol; backslash-escape the %s or use a string"
                        % (lineno(name[1]), "'" + text[name[1]:right[2]],
                           src(name), src(op), src(right), src(op)))
    last_right = None
    for i in sorted(ops):
        quoted, _ = ops[i]
        pair = operands(i) if quoted else None
        if pair is None:
            continue
        if pair[0] in seen or pair[0] == last_right:
            continue          # 已用第一種訊息報過，或是上一個 a-b 的右邊（a-b-c 只報一次）
        last_right = pair[1]
        left, op, right = toks[pair[0]], toks[i], toks[pair[1]]
        problems.append("line %d: %r inside quoted data ('( ), quote( )) - SKILL silently"
                        " keeps the form (%s %s %s), not one symbol; backslash-escape the %s"
                        % (lineno(left[1]), text[left[1]:right[2]], src(left), src(op),
                           src(right), src(op)))
    return problems


# ============================================================ 挖空字串與註解

# \ 後面這些字元照原樣留在 code，其餘換成同寬的 _，跳脫的 ( ; " 才不會再開括號、字串
# 或註解；換行留著，行號才對得上。
_ESCAPE_KEEP = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                         "0123456789_?-+\\\r\n")


def _blank_strings_and_comments(t: str) -> tuple[str, list[str]]:
    """字串與註解換成空白，其餘保留原位（偏移量與行號才會對得上）。"""
    problems = []
    depth = 0
    i = 0
    in_str = False
    out = []
    while i < len(t):
        c = t[i]
        if in_str:
            if c == '\\':
                out.append('  ')
                i += 2
                continue
            if c == '"':
                in_str = False
            out.append(' ')
        elif c == '"':
            in_str = True
            out.append(' ')
        elif c == '\\' and i + 1 < len(t):
            # 字串外的 \ 把下一個字元跳脫進符號：17.4 S024、25.1 S050 實測 '(a \( b)、
            # '(a \; b)、'(a \" b) 都是三個元素。那個字元不能再開括號、字串或註解，
            # 不在 _ESCAPE_KEEP 裡的換成同寬的符號字元 _。
            nxt = t[i + 1]
            out.append('\\')
            out.append(nxt if nxt in _ESCAPE_KEEP else '_')
            i += 2
            continue
        elif c == ';':
            while i < len(t) and t[i] != '\n':
                out.append(' ')
                i += 1
            continue
        elif c == '/' and i + 1 < len(t) and t[i + 1] == '*':
            # SKILL's other comment form. Without this arm every hyphenated
            # word inside a /* */ block ("read-only", "stale-mutex") trips the
            # no-space-around-minus rule: checking one comment-heavy SKILL file
            # produced 13 such false reports and not one real finding.
            # indexer.py already strips both forms; this brings the gate level
            # with it.
            # Newlines are preserved, like everywhere else here, so reported
            # line numbers still match the source.
            out.append('  ')
            i += 2
            closed = False
            while i < len(t):
                if t[i] == '*' and i + 1 < len(t) and t[i + 1] == '/':
                    out.append('  ')
                    i += 2
                    closed = True
                    break
                out.append('\n' if t[i] == '\n' else ' ')
                i += 1
            if not closed:
                # Fail closed: an unterminated block comment swallows the rest
                # of the file, so everything after it went unchecked.
                problems.append("unterminated /* block comment")
            continue
        else:
            out.append(c)
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if depth < 0:
                    problems.append("unbalanced ) at offset %d" % i)
                    depth = 0
        i += 1
    if in_str:
        problems.append("unterminated string")
    if depth != 0:
        problems.append("paren depth ends at %d, expected 0" % depth)
    return ''.join(out), problems


def check_text(text: str, *, protocol: bool = True) -> list[str]:
    """回傳問題清單，空清單代表通過。

    `protocol=False` 用在還沒被 `allegro_eval.wrap()` 包起來的裸片段 ——
    `ccBridgeSeq` / `ccBridgeRaw` 是 wrapper 加的，裸片段不該被要求。
    """
    code, problems = _blank_strings_and_comments(text)

    def lineno(off):
        return code[:off].count('\n') + 1

    # 「把運算式的結果當函式呼叫」。分組括號 `(` 後面直接接 `識別字(` 就是這個誤植：
    #   (if(a b c))      -> 先算 if，再把結果當函式呼叫  <- 就是害 bridge 卡住的那個
    #   (list(1 2))      -> 同上
    # 呼叫括號（`foo(`，`(` 緊貼識別字）與被 quote 的清單字面 `'(...)` 都不算。
    for m in re.finditer(r'\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(', code):
        j = m.start() - 1
        if j >= 0 and (IDENT.match(code[j]) or code[j] in "'>"):
            continue          # 呼叫括號，或 quote 後的清單字面
        problems.append("line %d: '(%s(' - SKILL calls the inner result as a function"
                        % (lineno(m.start()), m.group(1)))

    # `-`、`+` 不是 SKILL 的符號字元，兩側有沒有空白都一樣是運算子。
    # 17.4 S024 與 25.1 S050 headless 實測：`_la-_lb` 讀成 `(_la - _lb)`、得 3，
    # 所以無空白算術是正常寫法，不檢查（這裡曾有一條反過來的規則，已移除）。
    # 真正出事的是「以為寫了一個帶 `-` 的符號」，分兩種：
    #   'no-form          -> ('no - form)，執行時報 unbound variable - form
    #   '(no-form yes)    -> ((no - form) yes)，不報錯，清單裡靜默多出一個減法式
    #   （quote(no-form)、(quote no-form) 同第二種，靜默得到 (no - form)）
    # 要帶 `-` 的符號得寫 'no\-form 或 stringToSymbol("no-form")，哨兵值用字串最省事。
    # 哪些運算子落在資料裡，由上面的讀取器照實測讀法判斷。
    problems.extend(_hyphen_problems(text, code))

    # 回應協定要求
    if protocol:
        if 'ccBridgeSeq' not in text:
            problems.append("no ccBridgeSeq assignment - response will report seq: unknown")
        if 'ccBridgeRaw' not in text:
            problems.append("no ccBridgeRaw assignment - response will report ccBridgeNoResult")

    return problems


def check_bytes(raw: bytes, *, protocol: bool = True) -> list[str]:
    problems = []
    if raw[:3] == BOM:
        problems.append("BOM present - SKILL load() chokes on it")
    return problems + check_text(raw.decode('utf-8', 'replace'), protocol=protocol)


def check_file(path: str, *, protocol: bool = True) -> list[str]:
    with io.open(path, 'rb') as fh:
        raw = fh.read()
    return check_bytes(raw, protocol=protocol)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: req_check.py <req.il> [...]", file=sys.stderr)
        return 2
    bad = 0
    for p in argv:
        problems = check_file(p)
        for msg in problems:
            print("  FAIL " + msg)
        bad += len(problems)
        print("  %s : %s" % (p.replace('\\', '/').split('/')[-1],
                             "REJECTED" if problems else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
